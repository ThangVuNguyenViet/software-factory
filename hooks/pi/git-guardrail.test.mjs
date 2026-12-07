// The Pi git guardrail: the three blocks, nothing else, the message, who is blocked, and parity with hooks/claude/git-guardrail
// (the Python hook) on every command below. Node runs the .ts directly (type stripping).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import guardrail, { blockReason, isAgentSession, message, workspaceBlock } from './git-guardrail.ts';

const PYTHON_HOOK = join(dirname(fileURLToPath(import.meta.url)), '..', 'claude', 'git-guardrail');

const BLOCKED = [
  'git reset --hard', 'git reset --hard HEAD~1', 'cd a && git -C /tmp/r reset --hard HEAD', 'git branch -D x', 'git branch -Df x',
  'git branch --delete --force x', 'git status; git reset --hard', 'FOO=1 git -c a=b reset --hard', '/usr/bin/git reset --hard',
];
// Everything else the Python hook only notices (clean -f, checkout ., push --force) or never reads.
const PASSES = [
  'git push origin main', 'git push origin HEAD:main', 'git push origin HEAD:refs/heads/main', 'git push -u origin +main',
  'git push -u origin HEAD', 'git push origin feat/main', 'git push --force-with-lease origin feat/x', 'git push --force origin x', 'git push -f',
  'git push origin +x', 'git clean -xdf', 'git checkout -- .', 'FOO=1 git restore .', 'git branch -d x', 'git branch -a', 'git reset --soft HEAD~1',
  'git reset HEAD file', 'git checkout main', 'git commit -m "never git reset --hard && git push origin main"',
  'git commit -F - <<EOF\nreset --hard\nEOF', 'echo git reset --hard', 'ls', 'rm -rf node_modules', '',
];

test('blocks reset --hard and branch -D', () => {
  for (const c of BLOCKED) assert.ok(blockReason(c), c);
});

test('blocks nothing else', () => {
  for (const c of PASSES) assert.equal(blockReason(c), null, c);
});

test('the message names what and how to proceed', () => {
  assert.equal(message(blockReason('git reset --hard')), 'Blocked: git reset --hard throws away uncommitted work. If the owner wants it, ask them to run it themselves outside the agent.');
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

// ADR 0030 (sf#701): a hand removal of an open dispatcher task's workspace. A stand-in for `libexec/wt-cap --open-task` (tested in
// tests/test_wt_cap.py): any selector naming r-5-<role> is the workspace of the open task o/r#5.
function fakeWtCap() {
  const dir = mkdtempSync(join(tmpdir(), 'wtcap-'));
  const fake = join(dir, 'wt-cap');
  writeFileSync(fake, '#!/bin/sh\necho "$@" >> "$FAKE_WT_CAP_LOG"\ncase "$2" in *r-5*) printf \'o/r#5\\t~/Workspace/r\\n\'; exit 0;; esac\nexit 1\n', { mode: 0o755 });
  const log = join(dir, 'log');
  writeFileSync(log, '');
  return { GUARDRAIL_WT_CAP: fake, FAKE_WT_CAP_LOG: log };
}

const OPEN_TASK = [
  'orca worktree rm --worktree path:/w/r-5-build', 'orca worktree rm --environment brother-vm --worktree path:/w/r-5-grill --force',
  'orca worktree rm --worktree=name:r-5-build --json', 'git worktree remove /w/r-5-build', 'git -C /repo worktree remove --force r-5-build',
  'cd /w && git worktree remove r-5-build', 'ls; /opt/bin/orca worktree rm --worktree path:/w/r-5-build',
  'cd /w/r-5-build && git worktree remove .', 'orca worktree rm --worktree issue:r-5 --environment brother-vm',
];
const NOT_OPEN = [
  'orca worktree rm --worktree path:/w/r-6-build', 'git worktree remove /tmp/other', 'orca worktree ps', 'git worktree list',
  'echo orca worktree rm --worktree path:/w/r-5-build', 'git commit -m "orca worktree rm --worktree path:/w/r-5-build"',
];

test("refuses removing an open task's workspace, naming the task and the cleanup, and passes the rest", () => {
  const env = fakeWtCap();
  for (const c of OPEN_TASK) {
    const why = workspaceBlock(c, '/work', env);
    assert.equal(why, 'Blocked: workspace of open task o/r#5; the cleanup removes it when the task closes: libexec/wt-cap --repo ~/Workspace/r --orca.', c);
  }
  for (const c of NOT_OPEN) assert.equal(workspaceBlock(c, '/work', env), null, c);
});

test('the check gets the selector, the machine and an absolute path', () => {
  const env = fakeWtCap();
  workspaceBlock('orca worktree rm --environment brother-vm --worktree path:/w/r-5-grill', '/work', env);
  workspaceBlock('git -C /repo worktree remove --force r-5-build', '/work', env);
  workspaceBlock('git worktree remove r-5-build', '/here', env);
  assert.deepEqual(readFileSync(env.FAKE_WT_CAP_LOG, 'utf8').trim().split('\n'),
    ['--open-task path:/w/r-5-grill --environment brother-vm', '--open-task path:/repo/r-5-build', '--open-task path:/here/r-5-build']);
});

test('parity: the Python guardrail refuses (exit 2) exactly the workspaces this one refuses', () => {
  const env = fakeWtCap();
  for (const c of [...OPEN_TASK, ...NOT_OPEN]) {
    const py = spawnSync(PYTHON_HOOK, { input: JSON.stringify({ tool_input: { command: c }, cwd: '/work' }), encoding: 'utf8', env: { ...process.env, ...env } });
    const why = workspaceBlock(c, '/work', env);
    assert.equal(py.status === 2, why !== null, c);
    if (why) assert.ok(py.stderr.includes(why), c);
  }
});

test('tool_call: an agent session is refused an open task\'s workspace', async () => {
  const env = fakeWtCap();
  const saved = { ...process.env };
  Object.assign(process.env, env);
  try {
    const r = await load()({ toolName: 'bash', input: { command: 'orca worktree rm --worktree path:/w/r-5-build' } }, { mode: 'rpc', cwd: '/work' });
    assert.equal(r?.block, true);
    assert.match(r.reason, /workspace of open task o\/r#5/);
  } finally {
    for (const k of Object.keys(env)) if (saved[k] === undefined) delete process.env[k]; else process.env[k] = saved[k];
  }
});

// sf#744 (critic on PR #726): the removal runs only when the check answers "not a task's" (exit 1); any other answer, or none, refuses
// it, for every selector form; the Python hook decides the same.
function answeringWtCap() {
  const dir = mkdtempSync(join(tmpdir(), 'wtcap-'));
  const fake = join(dir, 'wt-cap');
  writeFileSync(fake, `#!/bin/sh
case "$FAKE_ANSWER" in
  open) printf 'o/r#5\\t~/Workspace/r\\n'; exit 0;;
  not) exit 1;;
  cannot) echo 'cannot tell: orca worktree show failed (exit 1: Orca is not running)'; exit 3;;
  crash) echo 'Traceback (most recent call last):' >&2; exit 2;;
  notab) echo 'o/r#5'; exit 0;;
esac
exit 9
`, { mode: 0o755 });
  return (answer) => ({ GUARDRAIL_WT_CAP: answer === 'missing' ? join(dir, 'no-such-wt-cap') : fake, FAKE_ANSWER: answer });
}

const SELECTOR_FORMS = [
  'orca worktree rm --worktree path:/w/x-build', 'orca worktree rm --worktree name:x-build', 'orca worktree rm --worktree branch:o/x-build',
  'orca worktree rm --worktree id:repo-1::/w/x-build', 'orca worktree rm --worktree issue:5 --environment brother-vm',
  'orca worktree rm --worktree identity:wt2:vm:abc', 'orca worktree rm --worktree folder:f1', 'git worktree remove x-build',
  'cd /w/x-build && git worktree remove .', 'git -C /w worktree remove x-build',
];
const ANSWERS = { open: 'refused', not: 'runs', cannot: 'refused', crash: 'refused', notab: 'refused', missing: 'refused' };

test("only a workspace that is not a task's runs; every other answer of the check refuses, in both hooks", () => {
  const envFor = answeringWtCap();
  for (const [answer, outcome] of Object.entries(ANSWERS)) {
    for (const c of SELECTOR_FORMS) {
      const env = envFor(answer);
      const why = workspaceBlock(c, '/work', env);
      assert.equal(why === null, outcome === 'runs', `${answer}: ${c}`);
      const py = spawnSync(PYTHON_HOOK, { input: JSON.stringify({ tool_input: { command: c }, cwd: '/work' }), encoding: 'utf8', env: { ...process.env, ...env } });
      assert.equal(py.status, outcome === 'runs' ? 0 : 2, `${answer}: ${c}`);
      if (why) assert.ok(py.stderr.includes(why), `${answer}: ${c}: ${py.stderr}`);
    }
  }
});

test('cannot tell names what failed and the way on', () => {
  const why = workspaceBlock('orca worktree rm --worktree issue:5 --environment brother-vm', '/work', answeringWtCap()('cannot'));
  assert.equal(why, "Blocked: cannot tell whether issue:5 is an open task's workspace (orca worktree show failed (exit 1: Orca is not running)); " +
    'retry, or leave it to the cleanup: libexec/wt-cap --repo <repo> --orca.');
});
