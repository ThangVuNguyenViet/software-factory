import test from 'node:test';
import assert from 'node:assert/strict';
import extension from './extension.ts';
import { shellWords } from './policy.mjs';

function harness(result = { code: 0, stdout: '{"session":{"kind":"orchestrator"}}' }) {
  const handlers = {};
  const notices = [];
  const executions = [];
  let active = ['read', 'bash', 'edit', 'custom'];
  const api = {
    on: (name, handler) => { handlers[name] = handler; },
    exec: async (...args) => { executions.push(args); if (result instanceof Error) throw result; return result; },
    getActiveTools: () => active,
    setActiveTools: (names) => { active = names; },
  };
  extension(api);
  return { handlers, notices, executions, active: () => active, start: () => handlers.session_start({}, { ui: { notify: (...args) => notices.push(args) } }) };
}

// Run environment-sensitive tests sequentially and restore the caller's AO id.
test('AO lifecycle and tool_call wiring', async (t) => {
  const saved = process.env.AO_SESSION_ID;
  try {
    await t.test('outside AO is a no-op', async () => {
      delete process.env.AO_SESSION_ID;
      const h = harness();
      await h.start();
      assert.equal(h.executions.length, 0);
      assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom']);
      assert.equal(h.handlers.tool_call({ toolName: 'edit' }), undefined);
    });
    process.env.AO_SESSION_ID = 'session with spaces';
    await t.test('orchestrator narrows tools and blocks calls even if re-enabled later', async () => {
      const h = harness();
      await h.start();
      assert.deepEqual(h.executions[0], ['ao', ['session', 'get', 'session with spaces', '--json'], { timeout: 10_000 }]);
      assert.deepEqual(h.active(), ['read', 'bash', 'grep', 'find', 'ls']);
      assert.equal(h.handlers.tool_call({ toolName: 'codemode', input: {} }).block, true);
      assert.equal(h.handlers.tool_call({ toolName: 'bash', input: { command: 'npm test' }, parentToolCallId: 'outer' }).block, true);
      assert.equal(h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --prompt "Do the work"' } }), undefined);
      const git = { toolName: 'bash', input: { command: 'git diff --stat main...HEAD' } };
      h.handlers.tool_call(git);
      assert.deepEqual(shellWords(git.input.command), ['git', '--no-pager', '-c', 'core.fsmonitor=false', 'diff', '--no-ext-diff', '--no-textconv', '--stat', 'main...HEAD']);
    });
    await t.test('worker adds codemode and keeps all other tools', async () => {
      const h = harness({ code: 0, stdout: '{"session":{"kind":"worker"}}' });
      await h.start();
      await h.start();
      assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom', 'codemode']);
      assert.equal(h.handlers.tool_call({ toolName: 'edit' }), undefined);
    });
    await t.test('direct session record is also accepted', async () => {
      const h = harness({ code: 0, stdout: '{"kind":"orchestrator"}' });
      await h.start();
      assert.deepEqual(h.active(), ['read', 'bash', 'grep', 'find', 'ls']);
    });
    for (const result of [new Error('not installed'), { code: 1 }, { code: 0, stdout: '{' }, { code: 0, stdout: '{}' }, { code: 0, stdout: 'null' }, { code: 0, stdout: '{"kind":"unknown"}' }, { code: 0, stdout: '{"kind":"worker"}', truncated: true }, { code: 0, killed: true }]) {
      await t.test(`lookup failure leaves tools unchanged: ${JSON.stringify(result)}`, async () => {
        const h = harness(result);
        await h.start();
        assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom']);
        assert.equal(h.notices.length, 1);
        assert.equal(h.notices[0][1], 'warning');
        assert.equal(h.handlers.tool_call({ toolName: 'write' }), undefined);
      });
    }
  } finally {
    if (saved === undefined) delete process.env.AO_SESSION_ID;
    else process.env.AO_SESSION_ID = saved;
  }
});
