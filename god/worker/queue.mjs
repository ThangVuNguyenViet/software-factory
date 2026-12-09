#!/usr/bin/env node
// Deterministic file-backed worker queue gated by ./bin/spawn-gate.sh.
// Usage:
//   node bin/queue.mjs enqueue --item <n> --spec-file <path> [--repo <id>] [--worktree <wt>] [--agent pi] [--model <id>] [--effort <level>] [--target auto|local|brother-vm] [--pin]
//   node bin/queue.mjs enqueue --role reviewer ... (optional label and --pr/--head/--implementor-dispatch bookkeeping only; no checks)
//   Optional on any enqueue: --base-branch <ref> (a new-child worktree starts from it), --name <worktree name>, --from <coordinator handle>.
// Owner, 4 Dec (critic per PR): a reviewer with --pr and --head is keyed by that PR head alone, so one PR head gets one critic: a second
// enqueue for it, from the implementor's own decision or from the router, prints EXISTS while it is queued, running or already reviewed
// (state/reviews.json). A reviewer with --pr needs no --item.
//   node bin/queue.mjs resume --dispatch <id> --spec-file <path> [--item <n>] [--subject <text>]
//   node bin/queue.mjs drain | retry [--item <n>] [--uncertain] | cancel --item <n> [--role worker|reviewer] | release-leases | status | clear
//   node bin/queue.mjs reports [--flush]   launch reports (Needs-you cards, Building lines) not posted yet; --flush posts them (legacy-ok: old queue code, deleted with the queue)
//   Optional on enqueue/resume: --building "<what in one sentence>" (the Building line), --no-drain (queue only; the next event drains).
// Items 187 and 205 (owner, 4 Dec):
//   - Every launch first rebuilds its selector from the target (lib/launch.mjs): a remote job gets only --repo id:<that server's
//     repo> with new-child, or an id: from that server's own worktree list; a folder project (~) starts in its own workspace.
//     A selector that already resolves passes through unchanged. Rebuilds are printed as WARN lines; nothing refuses.
//   - Before a remote start, that server's main checkout of the repo is fetched and fast-forwarded (git fetch + merge --ff-only, over
//     ssh). If it cannot fast-forward, that is reported once and the start goes ahead; never forced.
//   - A failed launch is written to state/drain.log in full. A permanent failure (bad selector, unknown project, folder cannot create)
//     gets one corrected retry at once when the selector can be rebuilt; if that fails too, or it cannot be rebuilt, the job leaves
//     the queue (worker-queue.rejected.json) and is reported ONCE on its item as Needs you with the full error text. A transient
//     failure stays queued and retries once on the next event; a second failure is reported the same way.
//   - Every worker start posts one line on its item: "Building: <what>, session <dispatch id>" (no model call).
// Statechart fixes (owner, 3 Dec; ~/tmp/statechart-loop/report.md): job keys (no duplicate job), cancel, the drain-again mark (no lost
// wake-up), retry on the next event (no timer), lease release and binding, the loop's running cap and one worker per ticket, and a
// stacked ticket that starts only on its blocker's open or merged PR.
//
// Owner decision (2026-12-03): this script only queues. It stores jobs and hands out the next one; the spawn gate
// (bin/spawn-gate.sh) is called only to release a job. It does not check the reviewer's model, effort, agent,
// worktree or independence, and it adds no effort default: what the caller passes is what is launched.
// (Still here: provider failover, the lock and the at-most-once claim. There is no launch rate limit (removed 2026-12-03). The
// one-worker-per-item refusal and --new-thread were removed on 2026-12-03: several workers per item are allowed.)
// Item 47 (concurrency):
//   - enqueue / resume / drain / clear run under one exclusive lock, state/worker-queue.lock/ (atomic mkdir,
//     owner file with pid + start time). A lock is stale when its owner pid is dead or it is older than
//     GOD_LOCK_STALE_MS (default 30 min); a stale lock is broken by an atomic rename, so only one process wins.
//   - A `drain` that cannot take the lock prints a message and exits 0 without touching the queue.
//     `enqueue` / `resume` / `clear` wait up to GOD_LOCK_WAIT_MS (default 120 s) so a job is never dropped.
//   - Launch is at-most-once: the job is saved with a `launching` claim BEFORE worker-start / send runs, and the queue is
//     saved after every job. If the process dies between launch and save, the next drain finds the claim, does NOT launch
//     the job again, and moves it to state/worker-queue.uncertain.json for a human to check (a job may be lost, never doubled).
// Item 182/183 (owner, 3 Dec): when a drain leaves jobs held by the spawn gate (disk, CPU or memory), it schedules ONE one-shot
// wake-up 10 minutes later, never while one is pending. The wake-up is a plain precheck (`queue.mjs wake`): it drains and then
// exits 1, so Orca skips the model run. If jobs are still held, that drain schedules one more, 10 minutes out. Not a poll:
// a drain with no gate hold schedules nothing.
// Item 206 (owner, 4 Dec): VM first. A new job's target defaults to auto; at its first launch lib/place.mjs places it: brother-vm
// when its repo is set up there, it is not pinned (--pin, a folder project, a repo missing on the VM, a Mac workspace) and the VM
// gate allows; else the Mac when its gate allows; else it waits (both hold: the one wake-up below). An explicit --target keeps its
// machine and asks only that gate. The queued job stays auto until it launches. A resume is never placed: it goes to the machine
// its worker lives on. Every launch writes PLACED to drain.log and "on brother-vm" / "on the Mac, because ..." in its Building line.
// `queue.mjs place --repo <name> [--worktree <sel>] [--target auto|local|brother-vm] [--pin]` prints the placement only (no lock,
// no launch; reads the real lists and gates).
// Env (tests): GOD_AUTOMATIONS_DISABLE (no wake-up at all), GOD_WAKE_DELAY_MS, GOD_BOT_NAME, ORCA_CLI_COMMAND, GOD_STATE_DIR, GOD_SPAWN_GATE, GOD_LOCK_STALE_MS, GOD_LOCK_WAIT_MS.

import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { homedir } from 'node:os';
import { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, statSync, writeFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { pickModel, noteFailure } from './lib/provider-health.mjs';
import { startPlan } from './lib/start-args.mjs';
import { resolveLaunch, orcaLookup, isPermanent, isSelectorFailure } from './lib/launch.mjs';
import { place, whereText, isAuto } from './lib/place.mjs';

const ROOT = dirname(dirname(fileURLToPath(import.meta.url)));
const STATE_DIR = process.env.GOD_STATE_DIR || join(ROOT, 'state');
const QUEUE_FILE = join(STATE_DIR, 'worker-queue.json');
const UNCERTAIN_FILE = join(STATE_DIR, 'worker-queue.uncertain.json');
const LOCK_DIR = join(STATE_DIR, 'worker-queue.lock');
const LOCK_STALE_MS = Number(process.env.GOD_LOCK_STALE_MS || 30 * 60 * 1000);
const LOCK_WAIT_MS = Number(process.env.GOD_LOCK_WAIT_MS || 120 * 1000);
const REVIEWS_FILE = join(STATE_DIR, 'reviews.json');
const GATE = process.env.GOD_SPAWN_GATE || join(ROOT, 'bin', 'spawn-gate.sh');
const ORCA = process.env.ORCA_CLI_COMMAND || 'orca';
const GH = process.env.GH_CLI_COMMAND || 'gh';
// Statechart fixes (3 Dec): the drain-again mark, the launch record, cancelled jobs, the loop's live tickets, the router's leases.
const DRAIN_AGAIN = join(STATE_DIR, 'worker-queue.drain-again');
const LAUNCHED_FILE = join(STATE_DIR, 'worker-queue.launched.json');
const CANCELLED_FILE = join(STATE_DIR, 'worker-queue.cancelled.json');
const REJECTED_FILE = join(STATE_DIR, 'worker-queue.rejected.json');
const LOOP_RUNNING_FILE = join(STATE_DIR, 'loop-running.json');
const LOOP_YAML = process.env.GOD_LOOP_YAML || join(homedir(), 'Workspace', 'software-factory', 'loop', 'loop.yaml');
const LEASES_FILE = process.env.GOD_LEASES_FILE ?? join(ROOT, '.pi', '.router-state', 'leases.json'); // '' = leave leases alone
const DRAIN_LOG = join(STATE_DIR, 'drain.log');
const REPORTS_FILE = join(STATE_DIR, 'launch-reports.json'); // [{ id, item, kind, args, posted, at, error }]
const SSH = process.env.GOD_SSH || 'ssh';
// Where `ssh` reaches each Orca server's machine. GOD_REMOTE_HOSTS (JSON) or state/remote-hosts.json override the default.
const REMOTE_HOSTS = (() => {
  try { if (process.env.GOD_REMOTE_HOSTS) return JSON.parse(process.env.GOD_REMOTE_HOSTS); } catch { /* default below */ }
  const f = join(STATE_DIR, 'remote-hosts.json');
  try { if (existsSync(f)) return JSON.parse(readFileSync(f, 'utf8')); } catch { /* default below */ }
  return { 'brother-vm': 'azuraith@brother-vm' };
})();

const readJson = (f, dflt) => { try { return JSON.parse(readFileSync(f, 'utf8')); } catch { return dflt; } };
// Atomic: write a temp file in the same directory, then rename over the target.
const writeJson = (f, v) => {
  mkdirSync(STATE_DIR, { recursive: true });
  const tmp = `${f}.${process.pid}.tmp`;
  writeFileSync(tmp, JSON.stringify(v, null, 2) + '\n');
  renameSync(tmp, f);
};
// A worker's spec is the task and nothing else (owner, 3 Dec, item 178: "does it actually need to keep replaying the same
// prompt instruction over and over again?"). The worker rules live once in the Worker rules section of ~/AGENTS.md; no footer is added.
// The one exception is task information: a remote branch job gets its push line (start-args note) as a plain sentence.
function specFor(specFile, note) {
  if (!note) return specFile;
  const dir = join(STATE_DIR, 'specs-remote');
  mkdirSync(dir, { recursive: true });
  const out = join(dir, specFile.split('/').pop());
  writeFileSync(out, `${readFileSync(specFile, 'utf8').replace(/\s*$/, '')}\n\n${note}\n`);
  return out;
}
const loadQueue = () => (existsSync(QUEUE_FILE) ? readJson(QUEUE_FILE, []) : []);
const saveQueue = (q) => writeJson(QUEUE_FILE, q);

// ---- items 187/205: drain.log, one report per failure, the Building line, the remote fast-forward ----
const stamp = () => { const d = new Date(); const p = (n) => String(n).padStart(2, '0'); return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`; };
// The full text, on one line (newlines shown as " | "), never cut.
const oneLine = (t) => String(t || '').trim().replace(/\s*\n\s*/g, ' | ');
function logDrain(line) { try { mkdirSync(STATE_DIR, { recursive: true }); writeFileSync(DRAIN_LOG, `${stamp()} ${line}\n`, { flag: 'a' }); } catch { /* the console still has it */ } }
const errText = (e) => `${e.stdout || ''}\n${e.stderr || e.message || ''}`.trim();
// Posts with the Orca CLI; a post that fails (for example run outside GOD's own chat) is kept as pending and posted by
// `queue.mjs reports --flush`, which GOD's router runs on its next turn. Each report id is posted at most once.
function postOnce(id, item, kind, args) {
  const rows = readJson(REPORTS_FILE, []);
  const old = rows.find((r) => r.id === id);
  if (old) return old.posted ? 'already' : 'pending';
  const row = { id, item: item || null, kind, args, posted: false, at: new Date().toISOString() };
  try { execFileSync(ORCA, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); row.posted = true; }
  catch (e) { row.error = oneLine(errText(e)); logDrain(`REPORT-PENDING ${kind} item ${item || '-'} (${id}): ${row.error}`); }
  writeJson(REPORTS_FILE, [...rows, row].slice(-500));
  return row.posted ? 'posted' : 'pending';
}
function reportFailure(job, text, why) {
  // Once per item and error text: copies of one request (a new spec file each time) still make one card.
  const id = `fail:${job.item || job.key || '-'}:${createHash('sha1').update(String(text)).digest('hex').slice(0, 10)}`;
  if (!job.item) { logDrain(`NOT-REPORTED job ${job.key || '-'} has no item: ${oneLine(text)}`); return 'no item'; }
  const dir = join(STATE_DIR, 'launch-reports');
  mkdirSync(dir, { recursive: true });
  const file = join(dir, `${id.replace(/[^\w-]/g, '_')}.md`);
  const sel = `--worktree ${job.worktree || 'new-child'}${job.repo ? ` --repo ${job.repo}` : ''}${job.target && job.target !== 'local' && job.target !== 'auto' ? ` --on ${job.target}` : ''}${job.target === 'auto' ? ' (placed at launch: VM first)' : ''}`;
  writeFileSync(file, [
    `Deep dive: queue job ${job.key || '-'} (no worker started), the launch failed ${why}.`,
    '',
    `Launch: ${job.kind === 'resume' ? `send to dispatch:${job.dispatch}` : `worker-start ${sel}`} (spec ${job.specFile}).`,
    'Full error, unchanged:',
    '',
    '```',
    String(text).trim(),
    '```',
  ].join('\n') + '\n');
  return postOnce(id, job.item, 'needs-you', ['bot', 'item', 'set', String(job.item), '--status', 'needs-you', '--comment-file', file,
    '--ask', 'This worker launch failed and was taken out of the queue. Fix the launch and start it again?',
    '--option', 'Yes, fix the launch and start it', '--option', 'No, drop it', '--recommended', '1']);
}
// One sentence for the Building line: --building, else the spec's first sentence (no model call).
function buildingWhat(job) {
  if (job.building) return String(job.building).trim();
  let t = '';
  try { t = readFileSync(job.specFile, 'utf8'); } catch { /* no spec */ }
  t = t.replace(/^Read only\..*$/m, '').replace(/[#>*`_]/g, ' ').replace(/\s+/g, ' ').trim();
  const first = (t.match(/^.{1,200}?[.!?](?=\s|$)/) || [t.slice(0, 160)])[0].trim();
  return first || 'the task in its spec';
}
function postBuilding(job, dispatch, where = null) {
  if (!job.item || !dispatch) return;
  const r = postOnce(`building:${dispatch}`, job.item, 'building', ['bot', 'item', 'comment', String(job.item), '--text', `Building: ${buildingWhat(job)}, session ${dispatch}${where ? `, ${where}` : ''}`]);
  if (r === 'posted') console.log(`BUILDING line posted on item ${job.item} for ${dispatch}`);
}
// Before a remote start: fetch origin there and fast-forward the repo's main checkout. Never forced; a failure is reported once
// (drain.log and a comment on the item) and the start goes ahead.
function syncRemote(job, repo) {
  const host = REMOTE_HOSTS[job.target];
  if (!repo?.path) return;
  if (!host) { logDrain(`FF-SKIP ${job.target}: no ssh host known (state/remote-hosts.json)`); return; }
  const q = (x) => `'${String(x).replace(/'/g, `'\\''`)}'`;
  const script = [
    `cd ${q(repo.path)} || exit 2`,
    'git fetch --quiet origin || exit 5',
    'b=$(git symbolic-ref --short -q HEAD); d=$(git symbolic-ref --short -q refs/remotes/origin/HEAD | sed "s#^origin/##")',
    'if [ -n "$d" ] && [ "$b" != "$d" ]; then echo "main checkout is on $b, not $d"; exit 3; fi',
    'if [ -n "$(git status --porcelain --untracked-files=no)" ]; then echo "main checkout has uncommitted changes"; exit 4; fi',
    'git merge --ff-only --quiet "@{u}" || exit 6',
    'echo "at $(git rev-parse --short HEAD)"',
  ].join('\n');
  try {
    const out = execFileSync(SSH, ['-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', host, script], { encoding: 'utf8', timeout: 120_000, stdio: ['ignore', 'pipe', 'pipe'] }).trim();
    console.log(`FF ${job.target} ${repo.name}: ${out}`);
    logDrain(`FF ${job.target} ${repo.name}: ${out}`);
  } catch (e) {
    const t = oneLine(errText(e)) || `exit ${e.status}`;
    console.error(`WARN: could not fast-forward ${repo.name} on ${job.target} (${t}); starting anyway.`);
    logDrain(`FF-FAILED ${job.target} ${repo.name}: ${t}`);
    if (job.item) postOnce(`ff:${job.target}:${repo.name}:${createHash('sha1').update(t).digest('hex').slice(0, 10)}`, job.item, 'ff', ['bot', 'item', 'comment', String(job.item), '--text',
      `The main checkout of ${repo.name} on ${job.target} could not be fast-forwarded before a worker started there (not forced; the worker started anyway): ${t}`]);
  }
}
let lookupCache = null;
const lookup = (target) => (lookupCache = lookupCache || orcaLookup((c, a) => execFileSync(c, a, { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024, stdio: ['ignore', 'pipe', 'pipe'] }), ORCA))(target);

// ---- item 183: one one-shot wake-up 10 minutes after a spawn-gate hold ----
const WAKE_NAME = 'Drain queue window reopen';
const WAKE_DELAY_MS = Number(process.env.GOD_WAKE_DELAY_MS || 10 * 60 * 1000);
const wakeList = () => JSON.parse(execFileSync(ORCA, ['automations', 'list', '--json'], { encoding: 'utf8' }))?.result?.automations ?? [];
// Pending: enabled and its time not reached yet. One whose time passed has fired (or is firing now: this drain may be it).
const wakePending = (a, now) => a.name === WAKE_NAME && a.enabled !== false && (!a.once?.by || a.once.by > now);
function wakeAlreadyScheduled(now = Date.now(), list = wakeList()) {
  return list.some((a) => wakePending(a, now));
}
function scheduleWake() {
  if (process.env.GOD_AUTOMATIONS_DISABLE === '1') return;
  try {
    const now = Date.now();
    const list = wakeList();
    if (wakeAlreadyScheduled(now, list)) { console.log(`Wake-up already scheduled ("${WAKE_NAME}"); not adding another.`); return; }
    // Fired one-shots of this wake-up are removed so they do not pile up in the automations list.
    for (const a of list) if (a.name === WAKE_NAME && !wakePending(a, now) && a.id) {
      try { execFileSync(ORCA, ['automations', 'remove', a.id], { encoding: 'utf8' }); } catch { /* keep going */ }
    }
    const by = new Date(now + WAKE_DELAY_MS).toISOString();
    // The precheck does the whole job with no model: it drains, then exits 1 so Orca skips the run (and the prompt).
    // Absolute node and this PATH, so the precheck finds node, orca and gh however Orca's scheduler starts it.
    const precheck = `PATH='${process.env.PATH || ''}' '${process.execPath}' '${join(ROOT, 'bin', 'queue.mjs')}' wake`;
    const prompt = 'NO_REPLY. (The precheck `node bin/queue.mjs wake` already drained the queue and always skips this run.)';
    const args = ['automations', 'create', '--bot', process.env.GOD_BOT_NAME || 'god', '--name', WAKE_NAME, '--once', '--by', by, '--runs-in', 'new', '--results-to', 'none', '--precheck', precheck, '--precheck-timeout', '600', '--prompt', prompt];
    execFileSync(ORCA, args, { encoding: 'utf8' });
    console.log(`Wake-up scheduled for ${by} ("${WAKE_NAME}").`);
  } catch (e) {
    console.error(`WARN: could not schedule the drain wake-up: ${(e.stderr || e.message || '').toString().trim()}`);
  }
}

const [cmdArg = 'status', ...rest] = process.argv.slice(2);
// wake: the hold wake-up's precheck. It is a drain that always exits 1, so Orca never starts the model run.
const wake = cmdArg === 'wake';
const cmd = wake ? 'drain' : cmdArg;
if (wake) process.on('exit', () => { process.exitCode = 1; });

// ---- exclusive lock ----
const sleepMs = (ms) => Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
const pidAlive = (pid) => { try { process.kill(pid, 0); return true; } catch (e) { return e.code === 'EPERM'; } };
let held = false;

function readOwner(dir) { return readJson(join(dir, 'owner.json'), null); }

function lockIsStale(dir) {
  const owner = readOwner(dir);
  let age;
  try { age = Date.now() - statSync(dir).mtimeMs; } catch { return false; }
  if (!owner || typeof owner.pid !== 'number') return age > Math.min(LOCK_STALE_MS, 30 * 1000); // owner file not written yet or damaged
  if (!pidAlive(owner.pid)) return true;
  return age > LOCK_STALE_MS;
}

function breakStale() {
  const tomb = `${LOCK_DIR}.stale.${process.pid}.${Date.now()}`;
  try { renameSync(LOCK_DIR, tomb); } catch { return; } // someone else broke it first
  // We may have moved a fresh lock that replaced the stale one between our check and the rename: put it back.
  if (!lockIsStale(tomb)) {
    try { renameSync(tomb, LOCK_DIR); return; } catch { /* a newer lock exists; fall through and drop the tomb */ }
  }
  rmSync(tomb, { recursive: true, force: true });
}

function tryLock() {
  mkdirSync(STATE_DIR, { recursive: true });
  for (let attempt = 0; attempt < 5; attempt++) {
    try {
      mkdirSync(LOCK_DIR);
      writeFileSync(join(LOCK_DIR, 'owner.json'), JSON.stringify({ pid: process.pid, cmd: cmd, startedAt: new Date().toISOString() }));
      held = true;
      return { ok: true };
    } catch (e) {
      if (e.code !== 'EEXIST') throw e;
      if (lockIsStale(LOCK_DIR)) { breakStale(); continue; }
      return { ok: false, owner: readOwner(LOCK_DIR) };
    }
  }
  return { ok: false, owner: readOwner(LOCK_DIR) };
}

function releaseLock() {
  if (!held) return;
  held = false;
  const owner = readOwner(LOCK_DIR);
  if (owner && owner.pid === process.pid) rmSync(LOCK_DIR, { recursive: true, force: true });
}
process.on('exit', releaseLock);
for (const sig of ['SIGINT', 'SIGTERM', 'SIGHUP']) process.on(sig, () => process.exit(128));

// drain: one try, then a clean exit. Everything else waits so its change is never dropped.
function lockOrExit({ wait }) {
  const deadline = Date.now() + (wait ? LOCK_WAIT_MS : 0);
  for (;;) {
    const r = tryLock();
    if (r.ok) return;
    if (Date.now() >= deadline) {
      const who = r.owner ? `pid ${r.owner.pid} (${r.owner.cmd}, since ${r.owner.startedAt})` : 'another process';
      if (wait) { console.error(`Could not take the queue lock held by ${who} within ${LOCK_WAIT_MS} ms; nothing changed.`); process.exit(1); }
      console.log(`Queue is locked by ${who}; another drain is running. It drains again when it finishes (drain-again mark left).`);
      process.exit(0);
    }
    sleepMs(100);
  }
}

function checkGate(target = 'local') {
  if (isAuto(target)) { const v = checkGate('brother-vm'); return v.allow ? v : checkGate('local'); }
  try {
    return { allow: true, out: execFileSync(GATE, [target], { encoding: 'utf8' }).trim() };
  } catch (e) {
    return { allow: false, out: (e.stdout || e.message || '').toString().trim() };
  }
}

function parseArgs(argv) {
  const args = {};
  for (let i = 0; i < argv.length; i++) {
    if (argv[i].startsWith('--')) {
      const k = argv[i].slice(2);
      args[k] = argv[i + 1] !== undefined && !argv[i + 1].startsWith('--') ? argv[++i] : true;
    }
  }
  return args;
}

// ---- statechart fixes (3 Dec, ~/tmp/statechart-loop/report.md) ----
// Job key: one key per (kind, role, item, repo, worktree, agent, model, target, dispatch, spec text). A second enqueue with the key of a
// queued job, or of a launched job whose worker is still live, adds nothing and prints EXISTS (rule NoRequestLaunchedTwice).
function jobKey(j) {
  if (j.role === 'reviewer' && j.pr && j.head) return createHash('sha1').update(JSON.stringify(['reviewer', j.pr, j.head])).digest('hex').slice(0, 12);
  let spec = '';
  try { spec = j.specFile ? readFileSync(j.specFile, 'utf8') : ''; } catch { /* a missing spec still gets a key */ }
  const parts = [j.kind, j.role, j.item, j.repo, j.worktree, j.agent, j.model, j.target, j.dispatch, spec];
  return createHash('sha1').update(JSON.stringify(parts)).digest('hex').slice(0, 12);
}
// Ticket and stack_on come only from --ticket / --stack-on on enqueue (the router passes them); specs carry no metadata block.
function specFacts(j) {
  const stackOn = j.stackOn || null;
  return { ticket: j.ticket || null, stackOn: stackOn === 'null' ? null : stackOn };
}
const appendJson = (f, rows, keep = 0) => { const a = readJson(f, []); a.push(...rows); writeJson(f, keep ? a.slice(-keep) : a); };

// A worker is running when Orca knows it and it is neither terminal nor exited (a dead worker is never counted).
function workerLive(dispatch) {
  if (!dispatch) return false;
  try {
    const r = JSON.parse(execFileSync(ORCA, ['orchestration', 'worker-show', '--dispatch', dispatch, '--json'], { encoding: 'utf8' })).result || {};
    return r.terminal !== true && !['exited', 'dead'].includes(r.liveness);
  } catch { return false; }
}

// Leases (the router's .pi/.router-state/leases.json): a queued lease whose job left the queue without a worker is released; one
// whose job launched is bound to that job's own worker (rules LeaseHasJob, LeaseOnOwnWorker). GOD_LEASES_FILE='' turns this off.
function settleLeases() {
  if (!LEASES_FILE || !existsSync(LEASES_FILE)) return { released: 0, bound: 0 };
  const leases = readJson(LEASES_FILE, null);
  if (!Array.isArray(leases)) return { released: 0, bound: 0 };
  const queued = new Set(loadQueue().map((j) => j.specFile));
  const launched = new Map(readJson(LAUNCHED_FILE, []).filter((r) => r.dispatch).map((r) => [r.specFile, r.dispatch]));
  let released = 0, bound = 0;
  const out = [];
  for (const l of leases) {
    if (l.dispatch_id || l.status !== 'queued' || !l.spec_file || queued.has(l.spec_file)) { out.push(l); continue; }
    const id = launched.get(l.spec_file);
    if (id) { out.push({ ...l, dispatch_id: id, status: 'started' }); bound++; } else released++;
  }
  if (released || bound) writeJson(LEASES_FILE, out);
  return { released, bound };
}

// The loop's running cap: none by default (owner, 2026-12-04: "there's still 2GB of room, use those more"; was 4). The spawn gate
// (memory over 18 GB, the whole machine; CPU; disk) holds each launch. GOD_LOOP_MAX_RUNNING or loop.yaml autostart.max_running still set a count.
function loopCap() {
  if (process.env.GOD_LOOP_MAX_RUNNING) return Number(process.env.GOD_LOOP_MAX_RUNNING);
  try { const m = readFileSync(LOOP_YAML, 'utf8').match(/^\s*max_running:\s*(\d+)/m); return m ? Number(m[1]) : Infinity; } catch { return Infinity; }
}
function liveTickets() {
  const rows = readJson(LOOP_RUNNING_FILE, []);
  const live = rows.filter((r) => workerLive(r.dispatch));
  if (live.length !== rows.length) writeJson(LOOP_RUNNING_FILE, live);
  return live;
}
// A stacked start needs its blocker's branch to have an open or a merged PR, never only a closed-unmerged one.
function stackProblem(job, stackOn) {
  if (!stackOn) return null;
  let cwd;
  try {
    const name = (job.repo || '').replace(/^name:/, '') || (specFacts(job).ticket || '').split('#')[0];
    const line = execFileSync(ORCA, ['repo', 'list'], { encoding: 'utf8' }).split('\n').map((l) => l.trim().split(/\s+/)).find((w) => w[1] === name);
    cwd = line ? line.slice(2).join(' ') : undefined;
  } catch { /* gh decides from the current folder */ }
  let prs;
  try { prs = JSON.parse(execFileSync(GH, ['pr', 'list', '--head', stackOn, '--state', 'all', '--json', 'state,number', '--limit', '20'], { encoding: 'utf8', cwd })); } catch (e) {
    return { hold: true, why: `could not read the PRs of ${stackOn}: ${(e.stderr || e.message || '').toString().trim().slice(0, 160)}` };
  }
  if (prs.some((p) => p.state === 'OPEN' || p.state === 'MERGED')) return null;
  return { hold: false, why: `stack_on ${stackOn} has no open or merged PR (${prs.map((p) => `#${p.number} ${p.state}`).join(', ') || 'none'})` };
}

const USAGE = 'Usage: queue.mjs enqueue [--target auto|local|brother-vm] [--pin]|resume|place --repo <name> [--worktree <sel>] [--target <t>] [--pin]|drain|retry [--item <n>] [--uncertain]|cancel --item <n> [--role worker|reviewer]|release-leases|reports [--flush]|status|precheck|clear';

if (cmd === 'status') {
  const q = loadQueue();
  console.log(`Gate: ${checkGate('local').out}`);
  console.log(`Queued jobs: ${q.length}`);
  for (const job of q) {
    console.log(`  - ${job.role === 'reviewer' ? 'REVIEWER ' : ''}item=${job.item} job=${job.key || '-'} state=${job.state || 'queued'}${job.lastTry ? ` (${job.lastTry.why})` : ''} target=${job.target || 'local'}${job.pin ? ' pinned' : ''} agent=${job.agent || 'pi'} model=${job.model || '-'} effort=${job.effort || '-'} spec=${job.specFile}`);
  }
  process.exit(0);
}

// Automation precheck: exit 0 = run the wake-up, 1 = skip (queue empty, or the gate still holds every queued job).
if (cmd === 'precheck') {
  const q = loadQueue();
  if (q.length === 0) { console.log('SKIP queue empty'); process.exit(1); }
  const targets = [...new Set(q.map((j) => j.target || 'local'))];
  const open = targets.find((t) => checkGate(t).allow);
  if (open === undefined) { console.log('SKIP spawn gate holds'); process.exit(1); }
  console.log(`RUN ${q.length} queued, gate allows ${open}`);
  process.exit(0);
}

// place: where a new job would start now, and why (item 206). No lock, no launch; reads the real lists and gates.
if (cmd === 'place') {
  const a = parseArgs(rest);
  const job = { kind: 'enqueue', repo: a.repo && a.repo !== true ? String(a.repo) : null, worktree: a.worktree && a.worktree !== true ? String(a.worktree) : 'new-child', target: a.target && a.target !== true ? String(a.target) : 'auto', ...(a.pin ? { pin: true } : {}) };
  const p = place(job, { gate: checkGate, lookup, home: ROOT });
  console.log(`${p.placement.toUpperCase()} asked=${p.asked}${p.pinned ? ' pinned' : ''}: ${p.placement === 'hold' ? p.why : whereText(p)}`);
  for (const l of p.gate) console.log(`  ${l}`);
  process.exit(p.placement === 'hold' ? 1 : 0);
}

if (cmd === 'reports') {
  const a = parseArgs(rest);
  if (a.flush) lockOrExit({ wait: true });
  const rows = readJson(REPORTS_FILE, []);
  const pending = rows.filter((r) => !r.posted);
  if (a.flush) {
    for (const r of pending) {
      try { execFileSync(ORCA, r.args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); r.posted = true; r.postedAt = new Date().toISOString(); delete r.error; console.log(`POSTED ${r.kind} item ${r.item} (${r.id})`); }
      catch (e) { r.error = oneLine(errText(e)); console.error(`STILL PENDING ${r.kind} item ${r.item} (${r.id}): ${r.error}`); }
    }
    writeJson(REPORTS_FILE, rows);
  } else for (const r of pending) console.log(`PENDING ${r.kind} item ${r.item} (${r.id}): orca ${r.args.map((x) => (/\s/.test(x) ? JSON.stringify(x) : x)).join(' ')}`);
  console.log(`Pending reports: ${rows.filter((r) => !r.posted).length}`);
  process.exit(0);
}

if (cmd === 'clear') {
  lockOrExit({ wait: true });
  saveQueue([]);
  const s = settleLeases();
  console.log(`Queue cleared. Leases released: ${s.released}.`);
  process.exit(0);
}

if (cmd === 'release-leases') {
  lockOrExit({ wait: true });
  const s = settleLeases();
  console.log(`Leases released: ${s.released}, bound to their own worker: ${s.bound}.`);
  process.exit(0);
}

// cancel: removes the item's queued jobs (never one claimed for launch) and releases their leases (rule CancelRemoves).
if (cmd === 'cancel') {
  const a = parseArgs(rest);
  if (!a.item || a.item === true) { console.error(USAGE); process.exit(2); }
  lockOrExit({ wait: true });
  const q = loadQueue();
  const hit = (j) => j.item === String(a.item) && !j.launching && (!a.role || j.role === a.role);
  const gone = q.filter(hit);
  if (gone.length) appendJson(CANCELLED_FILE, gone.map((j) => ({ ...j, cancelledAt: new Date().toISOString() })));
  saveQueue(q.filter((j) => !hit(j)));
  const s = settleLeases();
  const claimed = q.filter((j) => j.item === String(a.item) && j.launching).length;
  console.log(`Cancelled ${gone.length} queued job(s) for item ${a.item}; ${q.length - gone.length} job(s) left in the queue; leases released: ${s.released}.${claimed ? ` ${claimed} job(s) are being launched right now and were not cancelled.` : ''}`);
  process.exit(0);
}

if (!['enqueue', 'resume', 'drain', 'retry'].includes(cmd)) { console.error(`Unknown command ${cmd}. ${USAGE}`); process.exit(2); }

if (cmd === 'enqueue' || cmd === 'resume') {
  const a = parseArgs(rest);
  const reviewer = a.role === 'reviewer'; // a label only; reviewers are queued like any other job
  if (cmd === 'enqueue' && ((!a.item && !(reviewer && a.pr)) || !a['spec-file'])) {
    console.error('Usage: queue.mjs enqueue --item <n> --spec-file <path> [--repo <id>] [--worktree <wt>] [--agent pi] [--model <id>] [--effort <level>] [--target auto|local|brother-vm] [--pin] [--ticket <repo#n>] [--stack-on <branch>] [--base-branch <ref>] [--name <worktree name>] [--from <handle>] [--role reviewer --pr o/r#n --head <sha> --implementor-dispatch <ctx>]');
    process.exit(2);
  }
  if (cmd === 'resume' && (!a.dispatch || !a['spec-file'])) {
    console.error('Usage: queue.mjs resume --dispatch <id> --spec-file <path> [--item <n>] [--subject <text>] [--target local]');
    process.exit(2);
  }
  const job = {
    kind: cmd,
    role: reviewer ? 'reviewer' : 'worker',
    dispatch: a.dispatch || null,
    terminal: a.terminal || null,
    subject: a.subject || 'Resume',
    item: a.item ? String(a.item) : null,
    repo: a.repo || null,
    worktree: a.worktree || 'new-child',
    agent: a.agent || 'pi',
    model: a.model || null,
    effort: a.effort === undefined || a.effort === true ? null : String(a.effort),
    specFile: a['spec-file'] ? resolve(a['spec-file']) : null,
    // Item 206: a new job with no --target is placed at launch (VM first); a resume stays on its worker's machine.
    target: a.target && a.target !== true ? String(a.target) : cmd === 'resume' ? 'local' : 'auto',
    enqueuedAt: new Date().toISOString(),
  };
  if (a.pin === true || a.pin === 'true') job.pin = true;
  if (a.ticket && a.ticket !== true) job.ticket = String(a.ticket);
  if (a['stack-on'] && a['stack-on'] !== true) job.stackOn = String(a['stack-on']);
  for (const [flag, field] of [['base-branch', 'baseBranch'], ['name', 'name'], ['from', 'from'], ['building', 'building'], ['pr', 'pr'], ['head', 'head']]) if (a[flag] && a[flag] !== true) job[field] = String(a[flag]);
  if (reviewer) {
    Object.assign(job, {
      pr: a.pr || null,
      head: a.head || null,
      implementorDispatch: a['implementor-dispatch'] || null,
      implementorTerminal: a['implementor-terminal'] || null,
    });
  }
  job.key = jobKey(job);
  lockOrExit({ wait: true }); // held through the drain below until exit
  const q = loadQueue();
  const same = q.find((j) => j.key === job.key);
  const ran = same ? null : readJson(LAUNCHED_FILE, []).reverse().find((r) => r.key === job.key && workerLive(r.dispatch));
  // One critic per PR head (owner, 4 Dec): a head that already had its reviewer launched is not reviewed again, live or finished.
  const reviewed = same || ran || !(reviewer && job.pr && job.head) ? null
    : [...readJson(REVIEWS_FILE, [])].reverse().find((r) => r.pr === job.pr && r.head === job.head && r.reviewerDispatch);
  if (same) console.log(`EXISTS item ${job.item} job ${job.key}: already queued since ${same.enqueuedAt} (state ${same.state || 'queued'}); not added again (queue length: ${q.length}).`);
  else if (ran) console.log(`EXISTS item ${job.item} job ${job.key}: already running as ${ran.dispatch}; not added again (queue length: ${q.length}).`);
  else if (reviewed) console.log(`EXISTS item ${job.item} job ${job.key}: ${job.pr} at ${job.head.slice(0, 8)} already has its critic ${reviewed.reviewerDispatch} (one per PR head); not added again (queue length: ${q.length}).`);
  else {
    q.push(job);
    saveQueue(q);
    console.log(`Enqueued ${cmd}${reviewer ? ' (reviewer)' : ''} item ${job.item} job ${job.key} effort=${job.effort ?? '-'} (queue length: ${q.length}).`);
  }
  if (a['no-drain']) { console.log('Not drained (--no-drain): the next event drains it.'); process.exit(0); }
}

// drain: one try for the lock; when another process holds it, leave a drain-again mark instead of dropping the wake-up
// (rule NoLostWake). The mark is written before the lock is tried, and the holder looks for it after it releases the lock.
// retry: waits for the lock like enqueue, so a wake-up is never dropped; GOD runs it on the next event (a worker_done, a new message).
// --item <n> retries that item's jobs first; --uncertain also puts the item's uncertain jobs back (after a human found no worker).
if (cmd === 'drain') {
  writeFileSync(DRAIN_AGAIN, `${process.pid} ${new Date().toISOString()}\n`);
  lockOrExit({ wait: false });
}
if (cmd === 'retry') {
  const a = parseArgs(rest);
  lockOrExit({ wait: true });
  if (a.uncertain && a.item && a.item !== true) {
    const u = readJson(UNCERTAIN_FILE, []);
    const back = u.filter((j) => j.item === String(a.item));
    if (back.length) {
      writeJson(UNCERTAIN_FILE, u.filter((j) => j.item !== String(a.item)));
      saveQueue([...back.map(({ launching, movedAt, ...j }) => ({ ...j, state: 'queued' })), ...loadQueue()]);
      console.log(`Put ${back.length} uncertain job(s) of item ${a.item} back in the queue.`);
    }
  }
  if (a.item && a.item !== true) {
    const q = loadQueue();
    saveQueue([...q.filter((j) => j.item === String(a.item)), ...q.filter((j) => j.item !== String(a.item))]);
  }
}

let spawnedTotal = 0;
let refusedTotal = 0;
let gateHolds = 0;
for (let pass = 0; ; pass++) {
  rmSync(DRAIN_AGAIN, { force: true });
  const r = drainOnce();
  spawnedTotal += r.spawned;
  refusedTotal += r.refused;
  gateHolds = r.gateHolds || 0; // the last pass decides
  releaseLock();
  if (!existsSync(DRAIN_AGAIN) || pass >= 20) break;
  const t = tryLock();
  if (!t.ok) break; // the new holder sees the mark after it releases
  console.log('Another drain asked while this one ran: draining again.');
}
console.log(`Drain finished: spawned=${spawnedTotal}, refused=${refusedTotal}`);
// A held or failed job stays queued; GOD runs `queue.mjs retry` on the next event. A spawn-gate hold (disk, CPU, memory) also
// gets one one-shot wake-up 10 minutes out (owner, 3 Dec, item 182), never a second one while it is pending.
if (gateHolds) scheduleWake();
if (refusedTotal) process.exitCode = 1;

function drainOnce() {
  let q = loadQueue();
  // A claim left by a process that died between launch and save: never launch it again.
  const stuck = q.filter((j) => j.launching);
  if (stuck.length) {
    appendJson(UNCERTAIN_FILE, stuck.map((j) => ({ ...j, movedAt: new Date().toISOString() })));
    q = q.filter((j) => !j.launching);
    saveQueue(q);
    for (const j of stuck) console.error(`UNCERTAIN item ${j.item}${j.role === 'reviewer' ? ' (reviewer)' : ''}: a previous run claimed it at ${j.launching.at} (pid ${j.launching.pid}) and never recorded the result. Not launched again; check orca for a worker, then \`queue.mjs retry --item ${j.item} --uncertain\` if none. Saved in ${UNCERTAIN_FILE}.`);
  }
  if (q.length === 0) {
    settleLeases();
    console.log('Queue empty.');
    return { spawned: 0, refused: 0 };
  }
  const remaining = [];
  let spawned = 0;
  let refused = 0;
  let holds = 0;
  let gateHolds = 0;
  let tickets = null; // live loop tickets, read once per pass when a ticket job comes up
  const cap = loopCap();
  // Queue as saved at any moment: jobs still to try + jobs kept so far. Saved after every job.
  const persist = (i, claim) => saveQueue([...remaining, ...(claim ? [claim] : []), ...q.slice(i + 1)]);
  const keep = (i, job, state, why, error) => { remaining.push({ ...job, state, lastTry: { at: new Date().toISOString(), why: String(why).slice(0, 200), ...(error ? { error } : {}) } }); persist(i); };
  // A failed launch (items 187/205): drain.log gets the full text; a permanent one (or a second transient one) leaves the queue
  // and is reported once on the item; a first transient one stays queued for one retry on the next event.
  let failedTotal = 0;
  const failLaunch = (i, job, text, label) => {
    failedTotal++;
    const permanent = isPermanent(text);
    const tries = (job.transientRetries || 0) + 1;
    logDrain(`FAILED ${label} item ${job.item || '-'} job ${job.key || '-'} target ${job.target || 'local'} (${permanent ? 'permanent' : `transient, try ${tries}`}): ${oneLine(text)}`);
    // Run outside GOD's own chat: not the job's fault. It stays queued, uncounted, for GOD's own drain.
    if (/Only a bot writes items/i.test(text)) { keep(i, job, 'failed', text, String(text)); return; }
    if (!permanent && tries <= 1) { keep(i, { ...job, transientRetries: tries }, 'failed', text, String(text)); return; }
    appendJson(REJECTED_FILE, [{ ...job, rejectedAt: new Date().toISOString(), reasons: [String(text)] }]);
    persist(i);
    const r = reportFailure(job, text, permanent ? '(permanent: it cannot work as given)' : '(transient, twice)');
    logDrain(`REPORTED item ${job.item || '-'} job ${job.key || '-'}: ${r}`);
  };
  const drop = (i, job, why) => { appendJson(REJECTED_FILE, [{ ...job, rejectedAt: new Date().toISOString(), reasons: [why] }]); persist(i); refused++; };
  for (let i = 0; i < q.length; i++) {
    const job = q[i];
    // Item 206: a new job is placed at its first launch (VM first); a resume is never placed and asks its own machine's gate.
    let placed = null;
    let g;
    if (job.kind === 'enqueue') {
      placed = place(job, { gate: checkGate, lookup, home: ROOT });
      if (placed.placement === 'hold') {
        const why = `${placed.gate.join(' | ')} (${placed.why})`;
        console.log(`HOLD item ${job.item} job ${job.key || '-'}: ${why}`);
        logDrain(`HOLD item ${job.item || '-'} job ${job.key || '-'} asked=${placed.asked}${job.pin ? ' pinned' : ''}: ${why}`);
        keep(i, job, 'held', why);
        holds++;
        gateHolds++;
        continue;
      }
      g = placed.gates[placed.placement];
    } else {
      g = checkGate(job.target || 'local');
      if (!g.allow) {
        console.log(`HOLD item ${job.item} job ${job.key || '-'}: ${g.out}`);
        keep(i, job, 'held', g.out);
        holds++;
        gateHolds++;
        continue;
      }
    }
    // The job as launched: the placed machine. The queued copy keeps its own target (auto) until it has launched.
    const base = placed ? { ...job, target: placed.placement } : job;
    const { ticket, stackOn } = job.kind === 'enqueue' ? specFacts(job) : { ticket: null, stackOn: null };
    if (ticket) {
      tickets = tickets || liveTickets();
      const live = tickets.find((t) => t.ticket === ticket);
      if (live) { console.log(`EXISTS item ${job.item} job ${job.key || '-'} ticket ${ticket}: already running as ${live.dispatch}; job dropped.`); drop(i, job, `ticket ${ticket} already running as ${live.dispatch}`); continue; }
      if (tickets.length >= cap) { const why = `loop cap: ${tickets.length} of ${cap} ticket workers running`; console.log(`HOLD item ${job.item} job ${job.key || '-'}: ${why}`); keep(i, job, 'held', why); holds++; continue; }
      const sp = stackProblem(job, stackOn);
      if (sp && sp.hold) { console.log(`HOLD item ${job.item} job ${job.key || '-'}: ${sp.why}`); keep(i, job, 'held', sp.why); holds++; continue; }
      if (sp) { console.log(`REFUSED item ${job.item} job ${job.key || '-'}: ${sp.why}`); drop(i, job, sp.why); continue; }
    }
    persist(i, { ...job, launching: { pid: process.pid, at: new Date().toISOString() } }); // claim before launch
    if (job.kind === 'resume') {
      const args = ['orchestration', 'send', '--to', `dispatch:${job.dispatch}`, '--subject', job.subject || 'Resume', '--body-file', job.specFile];
      if (job.item) args.push('--item', job.item);
      try {
        const out = execFileSync(ORCA, args, { encoding: 'utf8' }).trim();
        console.log(`RESUMED dispatch ${job.dispatch} (${g.out}):\n${out}`);
        logDrain(`PLACED item ${job.item || '-'} job ${job.key || '-'} resume of ${job.dispatch}: stays on its worker's machine (a resume never moves)`);
        spawned++;
        if (job.building) postBuilding(job, (out.match(/ctx_[0-9a-f]{12}/g) || []).find((x) => x !== job.dispatch) || job.dispatch);
        appendJson(LAUNCHED_FILE, [{ key: job.key || null, item: job.item, specFile: job.specFile, dispatch: job.dispatch, kind: 'resume', at: new Date().toISOString() }], 500);
        persist(i);
      } catch (e) {
        const t = errText(e); const c = noteFailure(t, job.model); if (c) console.log(`COOLED ${c.provider.join(',')} for ${c.hours}h`); console.error(`FAILED resume ${job.dispatch}: ${t}`);
        failLaunch(i, job, t, `resume ${job.dispatch}`);
      }
      continue;
    }
    // Owner rule (3 Dec): a reviewer is never swapped to another model (never Sonnet). It launches as given; if its provider is
    // cooled the launch fails and the job stays queued for the next drain.
    if (job.model && job.role !== 'reviewer') {
      const picked = pickModel(job.model);
      if (picked !== job.model) { console.log(`FAILOVER item ${job.item}: ${job.model} -> ${picked} (provider cooled)`); job.model = picked; job.effort = null; }
    }
    // The selector, built from the target (lib/launch.mjs). Warnings only; a job with no way to start is a permanent failure.
    const argsFor = (j) => {
      const plan = startPlan(j);
      if (plan.problem) return { problem: plan.problem };
      const args = [...plan.args, '--spec-file', specFor(j.specFile, plan.note)];
      if (j.model) args.push('--model', j.model);
      if (j.model && j.effort) args.push('--effort', j.effort);
      return { args, plan };
    };
    const res = resolveLaunch(base, lookup);
    for (const w of res.warnings) { console.log(`WARN item ${job.item} job ${job.key || '-'}: ${w}`); logDrain(`REBUILT item ${job.item || '-'} job ${job.key || '-'}: ${w}`); }
    let launchJob = res.job;
    let built = res.problem ? { problem: res.problem } : argsFor(launchJob);
    if (built.problem) { console.error(`FAILED item ${job.item} job ${job.key || '-'}: ${built.problem}`); failLaunch(i, job, built.problem, 'start'); continue; }
    let { args, plan } = built;
    if (launchJob.target && launchJob.target !== 'local') {
      try { syncRemote(launchJob, lookup(launchJob.target).repos.find((r) => `id:${r.id}` === launchJob.repo || (launchJob.worktree || '').startsWith(`id:${r.id}::`))); }
      catch (e) { logDrain(`FF-FAILED ${launchJob.target}: ${oneLine(e.message)}`); }
    }
    try {
      let out;
      try { out = execFileSync(ORCA, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim(); }
      catch (e1) {
        const t1 = errText(e1);
        // One corrected retry, at once, when the failure is a selector the target cannot take and the selector can be rebuilt.
        if (/ctx_[0-9a-f]{12}/.test(t1) || job.rebuiltOnce || !isSelectorFailure(t1)) throw e1;
        lookupCache = null; // read the lists again
        const r2 = resolveLaunch(base, lookup, { strict: true });
        const b2 = r2.problem ? { problem: r2.problem } : argsFor(r2.job);
        if (b2.problem || JSON.stringify(b2.args) === JSON.stringify(args)) throw e1;
        logDrain(`FAILED start item ${job.item || '-'} job ${job.key || '-'} (selector; one corrected retry follows): ${oneLine(t1)}`);
        console.log(`RETRY item ${job.item} job ${job.key || '-'} with a rebuilt selector: ${r2.warnings.join('; ')}`);
        job.rebuiltOnce = true;
        launchJob = r2.job; args = b2.args; plan = b2.plan;
        out = execFileSync(ORCA, args, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }).trim();
      }
      console.log(`SPAWNED ${job.role === 'reviewer' ? 'reviewer ' : ''}item ${job.item} job ${job.key || '-'} model=${job.model || '-'} effort=${job.effort || '-'} target=${launchJob.target || 'local'} (${g.out}):\n${out}`);
      spawned++;
      const dispatch = (out.match(/ctx_[0-9a-f]{12}/) || [null])[0];
      console.log(`PLACED item ${job.item} job ${job.key || '-'} ${whereText(placed)} (asked ${placed.asked}${job.pin ? ', pinned' : ''})`);
      logDrain(`PLACED item ${job.item || '-'} job ${job.key || '-'} target=${launchJob.target || 'local'} asked=${placed.asked}${placed.pinned ? ' pinned' : ''} dispatch=${dispatch || '-'}: ${whereText(placed)} | ${placed.gate.join(' | ')}`);
      // --item can't go with --on: link the remote worker to its item now.
      if (plan.linkItem) {
        if (!dispatch) console.error(`WARN: item ${plan.linkItem} not linked: no ctx_ id in worker-start output; run orca bot item link ${plan.linkItem} dispatch:<ctx>.`);
        else try { execFileSync(ORCA, ['bot', 'item', 'link', plan.linkItem, `dispatch:${dispatch}`], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); console.log(`LINKED item ${plan.linkItem} dispatch:${dispatch}`); }
        catch (e) { console.error(`WARN: item ${plan.linkItem} not linked to ${dispatch} (${(e.stderr || e.message || '').toString().trim().slice(0, 160)}); run orca bot item link ${plan.linkItem} dispatch:${dispatch}.`); }
      }
      appendJson(LAUNCHED_FILE, [{ key: job.key || null, item: job.item, specFile: job.specFile, dispatch, ticket, target: launchJob.target || 'local', at: new Date().toISOString() }], 500);
      if (ticket && dispatch) { appendJson(LOOP_RUNNING_FILE, [{ ticket, dispatch, item: job.item, at: new Date().toISOString() }]); tickets = [...(tickets || []), { ticket, dispatch }]; }
      postBuilding(job, dispatch, whereText(placed));
      if (job.role === 'reviewer') {
        let implementorWorktreeId = null;
        try {
          const show = JSON.parse(execFileSync(ORCA, ['orchestration', 'worker-show', '--dispatch', job.implementorDispatch, '--json', '--full'], { encoding: 'utf8' }));
          implementorWorktreeId = show.result?.worker?.worktreeId || null;
        } catch { /* verify still checks the reviewer's own launch record */ }
        // Item 176: keep the implementor's session warm for the Must-Fix that may come back (cancels its auto-release).
        if (job.implementorDispatch) {
          try { execFileSync(ORCA, ['orchestration', 'worker-keep-open', '--dispatch', job.implementorDispatch], { encoding: 'utf8', stdio: ['ignore', 'pipe', 'pipe'] }); }
          catch (e) { console.error(`WARN: could not keep implementor ${job.implementorDispatch} open (${(e.stderr || e.message || '').toString().trim().slice(0, 160)}); a Must-Fix still resumes it.`); }
        }
        const reviews = readJson(REVIEWS_FILE, []);
        reviews.push({
          pr: job.pr, head: job.head, item: job.item,
          implementorDispatch: job.implementorDispatch, implementorWorktreeId,
          reviewerDispatch: dispatch, agent: job.agent, model: job.model, effort: job.effort,
          startedAt: new Date().toISOString(), verdict: null,
        });
        writeJson(REVIEWS_FILE, reviews);
        if (!dispatch) console.error('WARN: no ctx_ id in worker-start output; run review-gate.mjs bind --pr --head --reviewer-dispatch <ctx>.');
      }
      persist(i);
    } catch (e) {
      const t = errText(e);
      // A start that names a worker id may have started it (rule NoJobLaunchedTwice): never launch it again; a human checks.
      if (/ctx_[0-9a-f]{12}/.test(t)) {
        appendJson(UNCERTAIN_FILE, [{ ...job, movedAt: new Date().toISOString(), error: t.slice(0, 400) }]);
        console.error(`UNCERTAIN item ${job.item} job ${job.key || '-'}: worker-start failed after naming a worker (${t.slice(0, 160)}). Not launched again; check orca, then \`queue.mjs retry --item ${job.item} --uncertain\` if none.`);
        persist(i);
      } else {
        console.error(`FAILED item ${job.item} job ${job.key || '-'}: ${t}`);
        failLaunch(i, job, t, 'start');
      }
    }
  }
  saveQueue(remaining);
  const s = settleLeases();
  console.log(`Drain done: spawned=${spawned}, refused=${refused}, failed=${failedTotal}, held=${holds}, remaining=${remaining.length}${s.released || s.bound ? `, leases released=${s.released} bound=${s.bound}` : ''}`);
  return { spawned, refused, gateHolds };
}
