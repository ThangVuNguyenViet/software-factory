#!/usr/bin/env node
// PRIVILEGED. Deterministic file-backed worker queue gated by spawn-gate.sh. Installed outside every shared skill
// directory; state in GOD_STATE_DIR / GOD_GATES_CONFIG (lib/io.mjs stateDir).
//
//   queue.mjs enqueue --item <n> --spec-file <durable path> [--repo <id>] [--worktree <wt>] [--agent pi] [--model <id>] [--effort <lvl>]
//                     [--target local|<ssh host>] [--new-thread "<why>"] [--not-fixes "<why>"]
//   queue.mjs enqueue --role reviewer --item <n> --spec-file <spec.mjs output> --repo <id> --pr <o/r#n> --head <sha>
//                     --implementor-dispatch <ctx> [--implementor-terminal <handle>]
//   queue.mjs resume  --dispatch <ctx> --spec-file <durable path> [--item <n>] [--subject <text>] [--not-fixes "<why>"]
//   queue.mjs drain | status | clear
//
// ADVISORY since 2026-12-03 (owner: remove checks and restrictions for now). Every policy check below still runs and still
// finds its problems, but enqueue and drain print them as an ADVISORY and carry on: the job is queued and launched.
// What still stops a job: no brief to launch (no path, missing or empty file: drain removes the job and posts a blocker),
// the resource gate (spawn-gate.sh: RAM, CPU, disk) and the spawn rate limit (resource protection, a HOLD), the gate lock,
// malformed arguments, and a launch that Orca itself fails.
// Before 2026-12-03 enqueue refused (exit 1, nothing queued):
//   - a brief under /tmp (or any temp dir), a missing or empty brief;
//   - a new worker that is not Pi, an Opus effort other than medium, a second worker on an item (resume it instead);
//   - a new worker whose brief is review findings, or that names a PR with a recorded implementor: fixes go to that implementor;
//   - a resume carrying findings to any dispatch other than the PR's recorded original implementor;
//   - on an Item whose PR has a recorded implementor: a resume to another dispatch, or a new worker, unless --not-fixes "<why>"
//     (the binding holds even when the findings marker was removed); a resume to any reviewer dispatch;
//   - a reviewer that is not fresh Pi claude-code/claude-opus-5-5 medium in a new worktree, whose spec marker does not match,
//     or that the round counter does not allow (round in flight, head already reviewed, cap reached and no open Must-Fix).
// A queued reviewer is recorded as round <n> (status queued) under the lock; a launch makes it `launched`.
// Drain re-vets every job. A brief that has gone missing fails once: the job is removed, a named blocker is written to
// <state>/blockers.json and as a comment on its Item. A reviewer whose head moved is rejected and its round marked rejected.
// Concurrency, at-most-once launch and the spawn rate limit are unchanged from items 47 and 56 (no scheduled wake-ups).
// Env (tests): ORCA_CLI_COMMAND, GOD_STATE_DIR, GOD_GATES_CONFIG, GOD_SPAWN_GATE, GOD_GH_COMMAND, GOD_LOCK_STALE_MS,
//              GOD_LOCK_WAIT_MS, GOD_MAX_SPAWNS, GOD_SPAWN_WINDOW_MS, GOD_EPHEMERAL_DIRS, GOD_ITEM_LOOKUP=0.
import { execFileSync } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { briefMissing, briefProblem, parseArgs, readJson, stateDir, stateDirProblem, warn, writeJson } from '../lib/io.mjs';
import { makeLock } from '../lib/lock.mjs';
import {
  REVIEWER_AGENT, REVIEWER_MODEL, WORKER_AGENT, isOpus, parseFindingsMarker, parseSpecMarker, resolveEffort, reviewerProblems, workerProblems,
} from '../lib/policy.mjs';
import { addQueuedRound, emptyRounds, reviewerRoundProblems } from '../lib/rounds.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const STATE = stateDir();
const QUEUE_FILE = join(STATE, 'worker-queue.json');
const REJECTED_FILE = join(STATE, 'worker-queue.rejected.json');
const NOTED_FILE = join(STATE, 'worker-queue.advisories.json');
const UNCERTAIN_FILE = join(STATE, 'worker-queue.uncertain.json');
const BLOCKERS_FILE = join(STATE, 'blockers.json');
const ROUNDS_FILE = join(STATE, 'rounds.json');
const SPAWN_LOG = join(STATE, 'spawn-log.json');
const GATE = process.env.GOD_SPAWN_GATE || join(HERE, 'spawn-gate.sh');
const ORCA = process.env.ORCA_CLI_COMMAND || 'orca';
const GH = process.env.GOD_GH_COMMAND || 'gh';
const MAX_SPAWNS_PER_WINDOW = Number(process.env.GOD_MAX_SPAWNS || 3);
const SPAWN_WINDOW_MS = Number(process.env.GOD_SPAWN_WINDOW_MS || 8 * 60 * 1000);

const loadQueue = () => readJson(QUEUE_FILE, []);
const saveQueue = (q) => writeJson(QUEUE_FILE, q);
const loadRounds = () => readJson(ROUNDS_FILE, emptyRounds());
const recentSpawns = () => readJson(SPAWN_LOG, []).filter((t) => Date.now() - t < SPAWN_WINDOW_MS).length;
function noteSpawn() {
  const log = readJson(SPAWN_LOG, []).filter((t) => Date.now() - t < SPAWN_WINDOW_MS);
  log.push(Date.now());
  writeJson(SPAWN_LOG, log);
}
const readSpec = (f) => { try { return readFileSync(f, 'utf8'); } catch { return ''; } };

function reject(job, reasons) {
  const r = readJson(REJECTED_FILE, []);
  r.push({ ...job, rejectedAt: new Date().toISOString(), reasons });
  writeJson(REJECTED_FILE, r);
}

// A missing brief at drain: one named blocker on the Item, the job removed. Never retried silently.
function blockItem(job, reason) {
  const b = readJson(BLOCKERS_FILE, []);
  const entry = { item: job.item, kind: job.kind, role: job.role, dispatch: job.dispatch || null, pr: job.pr || null, specFile: job.specFile, reason, at: new Date().toISOString(), posted: false };
  if (job.item) {
    try {
      execFileSync(ORCA, ['bot', 'item', 'comment', String(job.item), '--text',
        `Blocked: the queued ${job.role === 'reviewer' ? 'reviewer' : job.kind} job was removed because ${reason}. Write the brief to a durable path and queue it again.`], { encoding: 'utf8', stdio: 'pipe' });
      entry.posted = true;
    } catch (e) { entry.postError = (e.stderr || e.message || '').toString().trim().slice(0, 200); }
  }
  b.push(entry);
  writeJson(BLOCKERS_FILE, b);
}

function checkGate(target = 'local') {
  try { return { allow: true, out: execFileSync(GATE, [target], { encoding: 'utf8' }).trim() }; }
  catch (e) { return { allow: false, out: (e.stdout || e.message || '').toString().trim() }; }
}

function livePrHead(pr) {
  const [repo, n] = pr.split('#');
  try { return execFileSync(GH, ['pr', 'view', n, '--repo', repo, '--json', 'headRefOid', '-q', '.headRefOid'], { encoding: 'utf8' }).trim(); }
  catch { return null; }
}

// Fixes go to the PR's recorded original implementor. Returns problems for a job carrying findings or naming a PR.
function implementorProblems(job, rounds) {
  const p = [];
  const f = parseFindingsMarker(readSpec(job.specFile));
  const pr = f?.pr || job.pr || null;
  const rec = pr ? rounds.prs[pr] : null;
  if (job.kind === 'enqueue' && job.role === 'worker') {
    if (f) p.push(`this brief is review findings for ${f.pr}; send it to the original implementor with queue.mjs resume --dispatch ${rec?.implementor?.dispatch ?? f.implementor}`);
    else if (rec?.implementor?.dispatch) p.push(`${pr} already has implementor ${rec.implementor.dispatch}; a new implementor is refused, resume it`);
  }
  if (job.kind === 'resume' && f) {
    const want = rec?.implementor?.dispatch || f.implementor;
    if (job.dispatch !== want) p.push(`findings for ${f.pr} go to the original implementor ${want}, not ${job.dispatch}`);
    if (f.implementor !== want) p.push(`findings name implementor ${f.implementor} but ${f.pr} was implemented by ${want}`);
  }
  // The binding, not only the marker (review of #439, S5): a brief with the marker stripped or rewritten is still fixes.
  // A resume reaches a reviewer never; on an Item with a recorded implementor, a resume to another dispatch or a new
  // worker needs --not-fixes "<why this is not fixes for the PR>".
  if (job.kind === 'resume' && Object.values(rounds.prs).some((r) => (r.rounds || []).some((x) => x.reviewerDispatch && x.reviewerDispatch === job.dispatch))) {
    p.push(`${job.dispatch} is a reviewer; reviewers are never resumed`);
  }
  const bound = job.item ? Object.values(rounds.prs).filter((r) => String(r.item) === String(job.item) && r.implementor?.dispatch) : [];
  if (bound.length && !job.notFixes && !p.length) {
    const who = bound.map((r) => `${r.pr} -> ${r.implementor.dispatch}`).join(', ');
    if (job.kind === 'resume' && !bound.some((r) => r.implementor.dispatch === job.dispatch)) {
      p.push(`item ${job.item} has implementor binding ${who}; fixes go only there, not to ${job.dispatch}. Pass --not-fixes "<why>" only for work that is not fixes for that PR`);
    }
    if (job.kind === 'enqueue' && job.role === 'worker') {
      p.push(`item ${job.item} has implementor binding ${who}; resume that implementor. Pass --not-fixes "<why>" only for work that is not fixes for that PR`);
    }
  }
  return p;
}

function vet(job, { atEnqueue = false } = {}) {
  const problems = [];
  const bp = briefProblem(job.specFile);
  if (bp) problems.push(bp);
  const rounds = loadRounds();
  if (job.role === 'reviewer') {
    const specText = readSpec(job.specFile);
    problems.push(...reviewerProblems({ ...job, specText }));
    if (atEnqueue && !problems.length) {
      problems.push(...reviewerRoundProblems(rounds.prs[job.pr], { head: job.head, implementorDispatch: job.implementorDispatch, marker: parseSpecMarker(specText) }));
    }
    return { job, problems };
  }
  problems.push(...implementorProblems(job, rounds));
  if (job.kind === 'resume') return { job, problems };
  problems.push(...workerProblems(job));
  const r = resolveEffort(job.model, job.effort);
  if (r.error) problems.push(r.error);
  else job = { ...job, effort: r.effort };
  if (job.effort && !job.model) problems.push('--effort needs --model');
  return { job, problems };
}

function existingWorkerFor(item, queue) {
  const queued = queue.find((j) => j.item === item && j.role === 'worker');
  if (queued) return `a queued job (${queued.kind})`;
  if (process.env.GOD_ITEM_LOOKUP === '0') return null;
  try {
    const out = execFileSync(ORCA, ['bot', 'item', 'show', String(item)], { encoding: 'utf8', timeout: 20000 });
    const live = out.split('\n').filter((l) => /^\s*dispatch:ctx_\w+/.test(l) && !/·\s*(failed|stopped|canceled)\s*$/.test(l));
    const m = live.length ? live[0].match(/dispatch:(ctx_\w+)/) : null;
    if (m) return `worker ${m[1]}`;
  } catch { /* item lookup unavailable: do not block */ }
  return null;
}

const [cmd = 'status', ...rest] = process.argv.slice(2);
const bad = stateDirProblem(STATE);
if (bad) warn(bad);
const lock = makeLock(STATE, `queue ${cmd}`);

if (cmd === 'status') {
  const q = loadQueue();
  console.log(`Gate: ${checkGate('local').out}`);
  console.log(`Queued jobs: ${q.length}`);
  for (const job of q) {
    console.log(`  - ${job.role === 'reviewer' ? `REVIEWER round ${job.round ?? '?'} ` : ''}item=${job.item} kind=${job.kind} target=${job.target || 'local'} agent=${job.agent || 'pi'} model=${job.model || '-'} effort=${job.effort || (isOpus(job.model) ? 'medium (default)' : '-')} spec=${job.specFile}${briefProblem(job.specFile) ? ' [BRIEF MISSING]' : ''}`);
  }
  process.exit(0);
}

if (cmd === 'clear') {
  lock.acquire({ wait: true });
  saveQueue([]);
  console.log('Queue cleared.');
  process.exit(0);
}

if (cmd === 'enqueue' || cmd === 'resume') {
  const a = parseArgs(rest);
  const reviewer = a.role === 'reviewer';
  if (a.role && !reviewer) { console.error(`Unknown --role ${a.role}`); process.exit(2); }
  if (cmd === 'enqueue' && (!a.item || !a['spec-file'])) { console.error('Usage: queue.mjs enqueue --item <n> --spec-file <path> ... (see the header)'); process.exit(2); }
  if (cmd === 'resume' && (!a.dispatch || !a['spec-file'])) { console.error('Usage: queue.mjs resume --dispatch <ctx> --spec-file <path> [--item <n>]'); process.exit(2); }
  const job = {
    kind: cmd, role: reviewer ? 'reviewer' : 'worker',
    dispatch: a.dispatch || null, terminal: a.terminal || null, subject: a.subject || 'Resume',
    item: a.item ? String(a.item) : null, repo: a.repo || null, pr: a.pr || null,
    worktree: a.worktree || 'new-child',
    agent: a.agent || (reviewer ? REVIEWER_AGENT : WORKER_AGENT),
    model: a.model || (reviewer ? REVIEWER_MODEL : null),
    effort: a.effort === undefined || a.effort === true ? null : String(a.effort),
    specFile: a['spec-file'] ? resolve(a['spec-file']) : null,
    target: a.target || 'local', enqueuedAt: new Date().toISOString(),
    notFixes: typeof a['not-fixes'] === 'string' && a['not-fixes'].trim() ? a['not-fixes'] : null,
  };
  if (reviewer) {
    Object.assign(job, { head: a.head || null, implementorDispatch: a['implementor-dispatch'] || null, implementorTerminal: a['implementor-terminal'] || null });
    if (job.effort === null) job.effort = 'medium';
  }
  lock.acquire({ wait: true }); // held through the drain below until exit
  if (cmd === 'enqueue' && !reviewer && !a['new-thread']) {
    const dup = existingWorkerFor(job.item, loadQueue());
    if (dup) {
      warn(`item ${job.item} already has ${dup}. Better: send the next step to it with queue.mjs resume --dispatch <ctx> --item ${job.item} --spec-file <msg>. Pass --new-thread "<why it is unrelated>" for separate work.`);
    }
  }
  const { job: vetted, problems } = vet(job, { atEnqueue: true });
  const unusable = briefMissing(vetted.specFile);
  if (unusable) {
    console.error(`REFUSED ${cmd}${reviewer ? ' (reviewer)' : ''}: ${unusable}; there is nothing to launch.`);
    process.exit(1);
  }
  if (problems.length) warn(`${cmd}${reviewer ? ' (reviewer)' : ''} queued anyway:\n  - ${problems.join('\n  - ')}`);
  if (reviewer) {
    const marker = parseSpecMarker(readSpec(vetted.specFile));
    if (marker && vetted.pr && vetted.head) {
      const rounds = loadRounds();
      addQueuedRound(rounds, { pr: vetted.pr, head: vetted.head, item: vetted.item, implementorDispatch: vetted.implementorDispatch, implementorTerminal: vetted.implementorTerminal, marker });
      writeJson(ROUNDS_FILE, rounds);
      vetted.round = marker.round;
      vetted.roundKind = marker.kind;
    } else warn('no review round recorded: the spec has no v2 marker or the job has no --pr/--head; review-gate.mjs verify will have no round to settle.');
  }
  const q = loadQueue();
  q.push(vetted);
  saveQueue(q);
  console.log(`Enqueued ${cmd}${reviewer ? ` (reviewer, round ${vetted.round} ${vetted.roundKind})` : ''} effort=${vetted.effort ?? '-'} (queue length: ${q.length}).`);
}

// The implementor's worktree, so verify can refuse a reviewer that ran in it.
function recordImplementorWorktree(job) {
  const rounds = loadRounds();
  const rec = rounds.prs[job.pr];
  if (!rec || rec.implementor?.worktreeId) return;
  try {
    const show = JSON.parse(execFileSync(ORCA, ['orchestration', 'worker-show', '--dispatch', rec.implementor.dispatch, '--json', '--full'], { encoding: 'utf8' }));
    const wt = show.result?.worker?.worktreeId;
    if (wt) { rec.implementor.worktreeId = wt; writeJson(ROUNDS_FILE, rounds); }
  } catch { /* verify still checks the reviewer's own launch record */ }
}

function setRound(job, patch) {
  const rounds = loadRounds();
  const r = (rounds.prs[job.pr]?.rounds || []).find((x) => x.n === job.round && x.head === job.head && ['queued', 'launched'].includes(x.status));
  if (!r) return;
  Object.assign(r, patch);
  writeJson(ROUNDS_FILE, rounds);
}

if (cmd === 'enqueue' || cmd === 'resume' || cmd === 'drain') {
  if (cmd === 'drain') lock.acquire({ wait: false });
  let q = loadQueue();
  const stuck = q.filter((j) => j.launching);
  if (stuck.length) {
    const u = readJson(UNCERTAIN_FILE, []);
    for (const j of stuck) u.push({ ...j, movedAt: new Date().toISOString() });
    writeJson(UNCERTAIN_FILE, u);
    q = q.filter((j) => !j.launching);
    saveQueue(q);
    for (const j of stuck) console.error(`UNCERTAIN item ${j.item}${j.role === 'reviewer' ? ' (reviewer)' : ''}: claimed at ${j.launching.at} (pid ${j.launching.pid}) with no recorded result. Not launched again; check orca, then re-enqueue if none.`);
  }
  if (q.length === 0) { console.log('Queue empty.'); process.exit(0); }
  const remaining = [];
  let spawned = 0; let refused = 0; let blocked = 0; const noted = [];
  const persist = (i, claim) => saveQueue([...remaining, ...(claim ? [claim] : []), ...q.slice(i + 1)]);
  for (let i = 0; i < q.length; i++) {
    const queued = q[i];
    const bp = briefMissing(queued.specFile);
    if (bp) {
      console.error(`BLOCKED item ${queued.item}: ${bp}. Job removed; blocker recorded on the item.`);
      blockItem(queued, bp);
      if (queued.role === 'reviewer') setRound(queued, { status: 'rejected', reason: bp });
      blocked++;
      persist(i);
      continue;
    }
    const { job, problems } = vet(queued);
    if (!problems.length && job.role === 'reviewer') {
      const live = livePrHead(job.pr);
      if (live === null) problems.push(`could not read the live head of ${job.pr}`);
      else if (live !== job.head) problems.push(`PR head moved to ${live}; a new reviewer spec for that head is better`);
    }
    if (problems.length) {
      warn(`item ${job.item}${job.role === 'reviewer' ? ' (reviewer)' : ''} launches anyway:\n  - ${problems.join('\n  - ')}`);
      noted.push({ ...queued, notedAt: new Date().toISOString(), reasons: problems });
    }
    const g = checkGate(job.target || 'local');
    if (g.allow && recentSpawns() >= MAX_SPAWNS_PER_WINDOW) {
      g.allow = false;
      g.out = `HOLD spawn rate: ${recentSpawns()} launches in the last ${Math.round(SPAWN_WINDOW_MS / 60000)} min (max ${MAX_SPAWNS_PER_WINDOW})`;
    }
    if (!g.allow) {
      console.log(`HOLD item ${job.item}: ${g.out}`);
      remaining.push(queued);
      persist(i);
      continue;
    }
    persist(i, { ...queued, launching: { pid: process.pid, at: new Date().toISOString() } });
    if (job.kind === 'resume') {
      const args = ['orchestration', 'send', '--to', `dispatch:${job.dispatch}`, '--subject', job.subject || 'Resume', '--body-file', job.specFile];
      if (job.item) args.push('--item', job.item);
      try {
        const out = execFileSync(ORCA, args, { encoding: 'utf8' }).trim();
        console.log(`RESUMED dispatch ${job.dispatch} (${g.out}):\n${out}`);
        spawned++; noteSpawn();
      } catch (e) {
        console.error(`FAILED resume ${job.dispatch}: ${(e.stderr || e.message || '').toString().trim()}`);
        remaining.push(queued);
      }
      persist(i);
      continue;
    }
    const args = ['orchestration', 'worker-start', '--item', job.item, '--worktree', job.worktree, '--agent', job.agent, '--spec-file', job.specFile];
    if (job.repo && (job.worktree === 'new-child' || job.worktree === 'new-top-level')) args.push('--repo', job.repo);
    if (job.model) args.push('--model', job.model);
    if (job.model && job.effort) args.push('--effort', job.effort);
    if (job.target && job.target !== 'local') args.push('--on', job.target);
    try {
      const out = execFileSync(ORCA, args, { encoding: 'utf8' }).trim();
      console.log(`SPAWNED ${job.role === 'reviewer' ? `reviewer round ${job.round} ` : ''}item ${job.item} model=${job.model || '-'} effort=${job.effort || '-'} (${g.out}):\n${out}`);
      spawned++; noteSpawn();
      if (job.role === 'reviewer') {
        const dispatch = (out.match(/ctx_[0-9a-f]{12}/) || [null])[0];
        setRound(job, { status: 'launched', reviewerDispatch: dispatch, launchedAt: new Date().toISOString() });
        recordImplementorWorktree(job);
        if (!dispatch) console.error(`WARN: no ctx_ id in worker-start output; run review-gate.mjs bind --pr ${job.pr} --head ${job.head} --reviewer-dispatch <ctx>.`);
      }
    } catch (e) {
      console.error(`FAILED item ${job.item}: ${(e.stderr || e.message || '').toString().trim()}`);
      remaining.push(queued);
    }
    persist(i);
  }
  saveQueue(remaining);
  if (noted.length) writeJson(NOTED_FILE, [...readJson(NOTED_FILE, []), ...noted]);
  console.log(`Drain done: spawned=${spawned}, refused=${refused}, blocked=${blocked}, remaining=${remaining.length}`);
  if (refused || blocked) process.exitCode = 1;
}

