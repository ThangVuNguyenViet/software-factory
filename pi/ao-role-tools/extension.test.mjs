import test from 'node:test';
import assert from 'node:assert/strict';
import { createAoRoleTools } from './role-tools.ts';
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
    // Several handlers can share an event (background.mjs and role-tools.ts); the last registration is role-tools'.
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
  return { handlers, notices, executions, registrations: () => registrations, active: () => active, start: (cwd = '/tmp/project') => handlers.session_start({}, { cwd, ui: { notify: (...args) => notices.push(args) } }) };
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
    await t.test('orchestrator gets bash only and every other tool is blocked', async () => {
      const h = harness();
      await h.start();
      assert.deepEqual(h.executions[0], ['ao', ['session', 'get', 'session with spaces', '--json'], { timeout: 10_000 }]);
      assert.equal(h.registrations(), 0, 'codemode is not registered for the orchestrator');
      assert.deepEqual(h.active(), ['bash']);
      for (const toolName of ['codemode', 'read', 'grep', 'find', 'ls', 'edit']) {
        assert.equal((await h.handlers.tool_call({ toolName, input: {} })).block, true, toolName);
      }
      assert.equal((await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao status' }, parentToolCallId: 'outer' })).block, true);
      assert.equal((await h.handlers.tool_call({ toolName: 'bash', input: { command: 'git status' } })).block, true);
      assert.equal(await h.handlers.tool_call({ toolName: 'bash', input: { command: 'ao spawn --prompt "Do the work"' } }), undefined);
      const status = { toolName: 'bash', input: { command: 'orchestrator-status --project app' } };
      assert.equal(await h.handlers.tool_call(status), undefined);
      assert.match(status.input.command, /\/libexec\/orchestrator-status --project app$/u, 'runs software-factory\'s own copy');
    });
    await t.test('orchestrator: long tool output, worker reports and long replies are cut by the hooks', async () => {
      const h = harness();
      await h.start();
      assert.match(h.handlers.tool_result({ content: [{ type: 'text', text: 'x'.repeat(9000) }] }).content[0].text, /output cut at 2500/u);
      const prompt = 'hi\n<ao-worker-reports>\nReports since your previous turn:\n\n[done] [T](ao://sessions/p/p-1)\nOne. Two.\n</ao-worker-reports>';
      assert.equal(h.handlers.input({ text: prompt }).text, 'hi\n<ao-worker-reports>\nReports since your previous turn: (one line per report; the session link has the full text)\n[done] T ao://sessions/p/p-1: One.\n</ao-worker-reports>');
      assert.ok(h.handlers.context({ messages: [{ role: 'user', content: prompt }] }).messages[0].content.includes('one line per report'));
      const message = { role: 'assistant', content: [{ type: 'text', text: '## Why\nlong' }] };
      assert.match(h.handlers.message_end({ message }).message.content[0].text, /Reply cut: an explanation section/u);
      assert.equal(h.handlers.turn_end({ outcome: 'completed', toolResults: [], entries: [] }).continue, true);
    });
    await t.test('an orchestrator checkout is restricted even when the AO lookup fails', async () => {
      const saved = process.env.AO_DATA_DIR;
      process.env.AO_DATA_DIR = '/data';
      try {
        const h = harness(new Error('ao down'));
        await h.start('/data/worktrees/hackathon/orchestrator');
        assert.deepEqual(h.active(), ['bash']);
        assert.equal(h.notices.length, 0);
        assert.equal((await h.handlers.tool_call({ toolName: 'read', input: {} })).block, true);
        // A worker checkout with a failed lookup stays unchanged (fail-open), as before.
        const w = harness(new Error('ao down'));
        await w.start('/data/worktrees/hackathon/hackathon-12');
        assert.deepEqual(w.active(), ['read', 'bash', 'edit', 'custom']);
      } finally {
        if (saved === undefined) delete process.env.AO_DATA_DIR;
        else process.env.AO_DATA_DIR = saved;
      }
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
      // Workers keep everything: no output cut, no report digest, no reply cap.
      assert.equal(h.handlers.tool_result({ content: [{ type: 'text', text: 'x'.repeat(9000) }] }), undefined);
      assert.equal(h.handlers.input({ text: 'Reports since your previous turn:\n\n[done] [T](ao://sessions/p/p-1)\nOne. Two.' }), undefined);
      assert.equal(h.handlers.message_end({ message: { role: 'assistant', content: [{ type: 'text', text: '## Why\n' + 'x'.repeat(5000) }] } }), undefined);
      // role-tools.ts routes every worker call through worker-gate.mjs.
      assert.match((await h.handlers.tool_call({ toolName: 'bash', input: { command: 'gh pr merge 1' } }, { cwd: process.cwd() })).reason, /never merge/u);
      assert.match((await h.handlers.tool_call({ toolName: 'Task', input: {} }, { cwd: process.cwd() })).reason, /owner rule W1/u);
    });
    await t.test('every ao spawn asks bin/machine capacity first, from either role, and a refusal blocks it', async () => {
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
    await t.test('Pi CLI host: codemode is built in; the worker keeps it and the orchestrator loses it', async () => {
      const w = harness({ code: 0, stdout: '{"kind":"worker"}' }, { codemode: 'builtin' });
      await w.start();
      assert.equal(w.registrations(), 0);
      assert.ok(w.active().includes('codemode'));
      const o = harness({ code: 0, stdout: '{"kind":"orchestrator"}' }, { codemode: 'builtin' });
      await o.start();
      assert.deepEqual(o.active(), ['bash']);
      assert.equal((await o.handlers.tool_call({ toolName: 'codemode', input: { code: 'return 1' } })).block, true);
    });
    await t.test('worker codemode registration failure warns and keeps the other tools', async () => {
      const w = harness({ code: 0, stdout: '{"kind":"worker"}' }, { codemode: 'broken' });
      await w.start();
      assert.deepEqual(w.active(), ['read', 'bash', 'edit', 'custom']);
      assert.match(w.notices[0][0], /codemode could not be registered/u);
    });
    await t.test('direct session record is also accepted', async () => {
      const h = harness({ code: 0, stdout: '{"kind":"orchestrator"}' });
      await h.start();
      assert.deepEqual(h.active(), ['bash']);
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
