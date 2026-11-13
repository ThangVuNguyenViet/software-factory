import test from 'node:test';
import assert from 'node:assert/strict';
import { createAoRoleTools } from './role-tools.ts';
import { shellWords } from './policy.mjs';
import { CAPACITY_BIN } from './capacity-guard.mjs';

// `codemode`: 'missing' (SDK host such as pi-acp), 'builtin' (Pi CLI) or 'broken'.
function harness(result = { code: 0, stdout: '{"session":{"kind":"orchestrator"}}' }, { codemode = 'missing', capacity = { code: 0, stdout: 'capacity: room' } } = {}) {
  const handlers = {};
  const notices = [];
  const executions = [];
  const registered = ['read', 'bash', 'edit', 'write', 'grep', 'find', 'ls', 'custom'];
  if (codemode === 'builtin') registered.push('codemode');
  let registrations = 0;
  let active = ['read', 'bash', 'edit', 'custom'];
  const api = {
    on: (name, handler) => { handlers[name] = handler; },
    exec: async (...args) => {
      executions.push(args);
      if (args[0] === CAPACITY_BIN) return capacity;
      if (result instanceof Error) throw result;
      return result;
    },
    getActiveTools: () => active,
    getAllTools: () => registered.map((name) => ({ name })),
    // Like Pi: unknown names are ignored.
    setActiveTools: (names) => { active = names.filter((name) => registered.includes(name)); },
  };
  createAoRoleTools((pi) => {
    assert.equal(pi, api);
    if (codemode === 'broken') throw new Error('no codemode');
    registrations++;
    registered.push('codemode');
  })(api);
  return { handlers, notices, executions, registrations: () => registrations, active: () => active, start: () => handlers.session_start({}, { ui: { notify: (...args) => notices.push(args) } }) };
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
      assert.equal(await h.handlers.tool_call({ toolName: 'edit' }), undefined);
    });
    process.env.AO_SESSION_ID = 'session with spaces';
    await t.test('orchestrator narrows tools to the read tools plus codemode and blocks the rest', async () => {
      const h = harness();
      await h.start();
      assert.deepEqual(h.executions[0], ['ao', ['session', 'get', 'session with spaces', '--json'], { timeout: 10_000 }]);
      assert.equal(h.registrations(), 1);
      assert.deepEqual(h.active(), ['read', 'bash', 'grep', 'find', 'ls', 'codemode']);
      assert.equal(await h.handlers.tool_call({ toolName: 'codemode', input: { code: 'return 1' } }), undefined);
      assert.equal((await h.handlers.tool_call({ toolName: 'edit', input: {} })).block, true);
      assert.equal((await h.handlers.tool_call({ toolName: 'bash', input: { command: 'npm test' }, parentToolCallId: 'outer' })).block, true);
      assert.equal((await h.handlers.tool_call({ toolName: 'write', input: {}, parentToolCallId: 'outer' })).block, true);
      assert.equal((await h.handlers.tool_call({ toolName: 'codemode', input: {}, parentToolCallId: 'outer' })).block, true);
      assert.equal(await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --prompt "Do the work"' } }), undefined);
      const git = { toolName: 'bash', input: { command: 'git diff --stat main...HEAD' } };
      await h.handlers.tool_call(git);
      assert.deepEqual(shellWords(git.input.command), ['git', '--no-pager', '-c', 'core.fsmonitor=false', 'diff', '--no-ext-diff', '--no-textconv', '--stat', 'main...HEAD']);
    });
    await t.test('worker adds codemode and keeps all other tools', async () => {
      const h = harness({ code: 0, stdout: '{"session":{"kind":"worker"}}' });
      await h.start();
      await h.start();
      assert.equal(h.registrations(), 1, 'registered once, then found');
      assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom', 'codemode']);
      assert.equal(await h.handlers.tool_call({ toolName: 'edit' }), undefined);
      assert.equal(await h.handlers.tool_call({ toolName: 'write', parentToolCallId: 'outer' }), undefined);
      assert.equal(h.notices.length, 0);
      // role-tools.ts routes every worker call through worker-gate.mjs.
      assert.match((await h.handlers.tool_call({ toolName: 'bash', input: { command: 'gh pr merge 1' } }, { cwd: process.cwd() })).reason, /never merge/u);
      assert.match((await h.handlers.tool_call({ toolName: 'Task', input: {} }, { cwd: process.cwd() })).reason, /owner rule W1/u);
    });
    await t.test('every ao spawn asks bin/capacity first, from either role, and a refusal blocks it', async () => {
      const full = { code: 1, stdout: 'capacity: spawn refused: swap is 95% used\nCheapest to retire first:\n  - hackathon-9 (hackathon, 400.0M): exited' };
      for (const kind of ['orchestrator', 'worker']) {
        const room = harness({ code: 0, stdout: `{"kind":"${kind}"}` });
        await room.start();
        assert.equal(await room.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --project paino --prompt x' } }, { cwd: process.cwd() }), undefined, kind);
        assert.deepEqual(room.executions.at(-1).slice(0, 2), [CAPACITY_BIN, ['check', '--project', 'paino']]);
        const h = harness({ code: 0, stdout: `{"kind":"${kind}"}` }, { capacity: full });
        await h.start();
        const blocked = await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --project paino --prompt x' } }, { cwd: process.cwd() });
        assert.equal(blocked.block, true, kind);
        assert.match(blocked.reason, /no room.*swap is 95% used.*hackathon-9/su);
        const nested = await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --project paino' }, parentToolCallId: 'outer' }, { cwd: process.cwd() });
        assert.equal(nested.block, true, `${kind} codemode script`);
        const runs = h.executions.length;
        assert.equal(await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao status' } }, { cwd: process.cwd() }), undefined);
        assert.equal(h.executions.length, runs, 'commands without ao spawn do not measure');
      }
    });
    await t.test('Pi CLI host: codemode is built in and not registered again', async () => {
      for (const kind of ['worker', 'orchestrator']) {
        const h = harness({ code: 0, stdout: `{"kind":"${kind}"}` }, { codemode: 'builtin' });
        await h.start();
        assert.equal(h.registrations(), 0);
        assert.ok(h.active().includes('codemode'), kind);
      }
    });
    await t.test('codemode registration failure keeps the guard and warns', async () => {
      const h = harness(undefined, { codemode: 'broken' });
      await h.start();
      assert.deepEqual(h.active(), ['read', 'bash', 'grep', 'find', 'ls']);
      assert.equal((await h.handlers.tool_call({ toolName: 'edit', input: {} })).block, true);
      assert.match(h.notices[0][0], /codemode could not be registered/u);
      const w = harness({ code: 0, stdout: '{"kind":"worker"}' }, { codemode: 'broken' });
      await w.start();
      assert.deepEqual(w.active(), ['read', 'bash', 'edit', 'custom']);
    });
    await t.test('direct session record is also accepted', async () => {
      const h = harness({ code: 0, stdout: '{"kind":"orchestrator"}' });
      await h.start();
      assert.deepEqual(h.active(), ['read', 'bash', 'grep', 'find', 'ls', 'codemode']);
    });
    for (const result of [new Error('not installed'), { code: 1 }, { code: 0, stdout: '{' }, { code: 0, stdout: '{}' }, { code: 0, stdout: 'null' }, { code: 0, stdout: '{"kind":"unknown"}' }, { code: 0, stdout: '{"kind":"worker"}', truncated: true }, { code: 0, killed: true }]) {
      await t.test(`lookup failure leaves tools unchanged: ${JSON.stringify(result)}`, async () => {
        const h = harness(result);
        await h.start();
        assert.deepEqual(h.active(), ['read', 'bash', 'edit', 'custom']);
        assert.equal(h.registrations(), 0);
        assert.equal(h.notices.length, 1);
        assert.equal(h.notices[0][1], 'warning');
        assert.equal(await h.handlers.tool_call({ toolName: 'write' }), undefined);
      });
    }
  } finally {
    if (saved === undefined) delete process.env.AO_SESSION_ID;
    else process.env.AO_SESSION_ID = saved;
  }
});
