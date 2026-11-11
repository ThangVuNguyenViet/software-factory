import test from 'node:test';
import assert from 'node:assert/strict';
import extension from './extension.ts';

const DATA = '/Users/me/.ao/data';
const WORKER_CWD = `${DATA}/worktrees/hackathon/hackathon-104`;
const ORCHESTRATOR_CWD = `${DATA}/worktrees/hackathon/orchestrator/hackathon-orchestrator`;

function harness(result = { code: 0, stdout: '{"session":{"kind":"orchestrator"}}' }, cwd = WORKER_CWD) {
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
  return { handlers, notices, executions, active: () => active, start: () => handlers.session_start({}, { cwd, ui: { notify: (...args) => notices.push(args) } }) };
}

const LOOKUP_FAILURES = [new Error('not installed'), { code: 1 }, { code: 0, stdout: '{' }, { code: 0, stdout: '{}' }, { code: 0, stdout: 'null' }, { code: 0, stdout: '{"kind":"unknown"}' }, { code: 0, stdout: '{"kind":"worker"}', truncated: true }, { code: 0, killed: true }];

// Run environment-sensitive tests sequentially and restore the caller's AO variables.
test('AO lifecycle and tool_call wiring', async (t) => {
  const saved = { id: process.env.AO_SESSION_ID, data: process.env.AO_DATA_DIR };
  try {
    process.env.AO_DATA_DIR = DATA;
    await t.test('outside AO is a no-op', async () => {
      delete process.env.AO_SESSION_ID;
      const h = harness(undefined, ORCHESTRATOR_CWD);
      await h.start();
      assert.equal(h.executions.length, 0);
      assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom']);
      assert.equal(h.handlers.tool_call({ toolName: 'edit' }), undefined);
    });
    process.env.AO_SESSION_ID = 'session with spaces';
    await t.test('orchestrator keeps only bash and blocks everything but ao, even if re-enabled later', async () => {
      const h = harness();
      await h.start();
      assert.deepEqual(h.executions[0], ['ao', ['session', 'get', 'session with spaces', '--json'], { timeout: 10_000 }]);
      assert.deepEqual(h.active(), ['bash']);
      for (const toolName of ['read', 'grep', 'codemode']) assert.equal(h.handlers.tool_call({ toolName, input: {} }).block, true);
      assert.equal(h.handlers.tool_call({ toolName: 'bash', input: { command: 'gh pr view 556' }, parentToolCallId: 'outer' }).block, true);
      assert.equal(h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --prompt "Do the work"' } }), undefined);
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
      assert.deepEqual(h.active(), ['bash']);
    });
    await t.test('orchestrator checkout restricts even when AO reports a worker', async () => {
      const h = harness({ code: 0, stdout: '{"session":{"kind":"worker"}}' }, ORCHESTRATOR_CWD);
      await h.start();
      assert.deepEqual(h.active(), ['bash']);
    });
    for (const result of LOOKUP_FAILURES) {
      await t.test(`lookup failure in an orchestrator checkout still restricts: ${JSON.stringify(result)}`, async () => {
        const h = harness(result, ORCHESTRATOR_CWD);
        await h.start();
        assert.deepEqual(h.active(), ['bash']);
        assert.equal(h.notices.length, 0);
        assert.equal(h.handlers.tool_call({ toolName: 'read', input: {} }).block, true);
      });
      await t.test(`lookup failure elsewhere leaves tools unchanged: ${JSON.stringify(result)}`, async () => {
        const h = harness(result);
        await h.start();
        assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom']);
        assert.equal(h.notices.length, 1);
        assert.equal(h.notices[0][1], 'warning');
        assert.equal(h.handlers.tool_call({ toolName: 'write' }), undefined);
      });
    }
  } finally {
    for (const [key, value] of [['AO_SESSION_ID', saved.id], ['AO_DATA_DIR', saved.data]]) {
      if (value === undefined) delete process.env[key];
      else process.env[key] = value;
    }
  }
});
