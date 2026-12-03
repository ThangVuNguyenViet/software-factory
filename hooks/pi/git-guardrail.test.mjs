// The Pi git guardrail: the three blocks, nothing else, the message, who is blocked, and parity with hooks/claude/git-guardrail
// (the Python hook) on every command below. Node runs the .ts directly (type stripping).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import guardrail, { blockReason, isAgentSession, message } from './git-guardrail.ts';

const PYTHON_HOOK = join(dirname(fileURLToPath(import.meta.url)), '..', 'claude', 'git-guardrail');

const BLOCKED = [
  'git reset --hard', 'git reset --hard HEAD~1', 'cd a && git -C /tmp/r reset --hard HEAD', 'git branch -D x', 'git branch -Df x',
  'git branch --delete --force x', 'git push origin main', 'git push origin HEAD:main', 'git push origin HEAD:refs/heads/main',
  'git push -u origin +main', 'git status; git reset --hard', 'FOO=1 git -c a=b reset --hard', '/usr/bin/git reset --hard',
];
// Everything else the Python hook only notices (clean -f, checkout ., push --force) or never reads.
const PASSES = [
  'git push -u origin HEAD', 'git push origin feat/main', 'git push --force-with-lease origin feat/x', 'git push --force origin x', 'git push -f',
  'git push origin +x', 'git clean -xdf', 'git checkout -- .', 'FOO=1 git restore .', 'git branch -d x', 'git branch -a', 'git reset --soft HEAD~1',
  'git reset HEAD file', 'git checkout main', 'git commit -m "never git reset --hard && git push origin main"',
  'git commit -F - <<EOF\nreset --hard\nEOF', 'echo git reset --hard', 'ls', 'rm -rf node_modules', '',
];

test('blocks reset --hard, branch -D and a push to main', () => {
  for (const c of BLOCKED) assert.ok(blockReason(c), c);
});

test('blocks nothing else', () => {
  for (const c of PASSES) assert.equal(blockReason(c), null, c);
});

test('the message names what and how to proceed', () => {
  assert.equal(message(blockReason('git reset --hard')), 'Blocked: git reset --hard throws away uncommitted work. If the owner wants it, ask them to run it themselves outside the agent.');
  assert.match(message(blockReason('git push origin main')), /^Blocked: a push to main\. .*outside the agent\.$/);
});

test('parity: the Python guardrail blocks (exit 2) exactly what this one blocks', () => {
  for (const c of [...BLOCKED, ...PASSES]) {
    const py = spawnSync(PYTHON_HOOK, { input: JSON.stringify({ tool_input: { command: c } }), encoding: 'utf8' });
    assert.equal(py.status === 2, blockReason(c) !== null, c);
    if (py.status === 2) assert.ok(py.stderr.includes(blockReason(c)), c);
  }
});

test('who is an agent session: not the interactive TUI, or an Orca structured session', () => {
  assert.equal(isAgentSession('rpc', {}), true);
  assert.equal(isAgentSession('print', {}), true);
  assert.equal(isAgentSession('json', {}), true);
  assert.equal(isAgentSession('tui', { ORCA_STRUCTURED_SESSION: '1' }), true);
  assert.equal(isAgentSession('tui', { ORCA_PANE_KEY: 'x', PI_CODING_AGENT: 'true' }), false);
  assert.equal(isAgentSession('tui', {}), false);
});

function load() {
  const handlers = {};
  guardrail({ on: (name, fn) => { handlers[name] = fn; } });
  assert.deepEqual(Object.keys(handlers), ['tool_call']);
  return handlers.tool_call;
}

test('tool_call: blocks the model in an agent session, for bash, bg_run and a capitalised Bash, and passes the rest', async () => {
  const call = load();
  const rpc = { mode: 'rpc' };
  for (const toolName of ['bash', 'Bash', 'bg_run']) {
    const r = await call({ toolName, input: { command: 'git branch -D old' } }, rpc);
    assert.equal(r.block, true, toolName);
    assert.match(r.reason, /^Blocked: git branch -D/);
  }
  assert.equal(await call({ toolName: 'bash', input: { command: 'git status' } }, rpc), undefined);
  assert.equal(await call({ toolName: 'read', input: { command: 'git reset --hard' } }, rpc), undefined);
  assert.equal(await call({ toolName: 'write', input: { path: 'x', content: 'git push origin main' } }, rpc), undefined);
  assert.equal(await call({ toolName: 'bash', input: {} }, rpc), undefined);
});

test("tool_call: an interactive TUI that is not an Orca structured session (the owner's terminal) is never blocked", async () => {
  const call = load();
  const saved = process.env.ORCA_STRUCTURED_SESSION;
  delete process.env.ORCA_STRUCTURED_SESSION;
  try {
    assert.equal(await call({ toolName: 'bash', input: { command: 'git reset --hard' } }, { mode: 'tui' }), undefined);
    process.env.ORCA_STRUCTURED_SESSION = '1';
    assert.equal((await call({ toolName: 'bash', input: { command: 'git reset --hard' } }, { mode: 'tui' })).block, true);
  } finally {
    if (saved === undefined) delete process.env.ORCA_STRUCTURED_SESSION; else process.env.ORCA_STRUCTURED_SESSION = saved;
  }
});
