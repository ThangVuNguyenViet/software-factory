// Queue: migrated from GOD proposed/item-34 (effort, reviewer launch rules, legacy drain) and extended for item 68
// (durable briefs, missing-brief blocker, Pi-only workers, original-implementor routing).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { BLOCKED, HEAD, HEAD2, IMPL, OTHER_IMPL, PR, buildSpec, launchReviewer, reviewerArgs, sandbox, verify, writeManifest } from './helpers.mjs';

// ---------- Opus effort ----------

test('Opus with no effort defaults to medium and launches with --effort medium', () => {
  const s = sandbox();
  const r = s.queue('enqueue', '--item', '5', '--spec-file', s.brief(), '--repo', 'id:r', '--model', 'claude-code/claude-opus-5-5');
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls()[0], /worker-start .*--agent pi .*--model claude-code\/claude-opus-5-5 --effort medium/);
});

test('Opus with explicit medium is accepted', () => {
  const s = sandbox();
  assert.equal(s.queue('enqueue', '--item', '5', '--spec-file', s.brief(), '--model', 'anthropic/claude-opus-5-5', '--effort', 'medium').status, 0);
  assert.match(s.calls()[0], /--effort medium/);
});

for (const bad of ['high', 'low', 'xhigh', 'max', 'minimal', 'off']) {
  test(`Opus with --effort ${bad} is advised against at enqueue and launches as asked (advisory since 2026-12-03)`, () => {
    const s = sandbox();
    const r = s.queue('enqueue', '--item', '5', '--spec-file', s.brief(), '--model', 'claude-code/claude-opus-5-5', '--effort', bad);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /ADVISORY \(not blocked\)[\s\S]*effort medium/);
    assert.equal(s.calls().length, 1);
    assert.match(s.calls()[0], new RegExp(`--effort ${bad}`));
  });
}

test('Sonnet keeps its explicit effort; no-model worker gets no --model/--effort', () => {
  const s = sandbox();
  assert.equal(s.queue('enqueue', '--item', '6', '--spec-file', s.brief(), '--model', 'claude-code/claude-sonnet-5-5', '--effort', 'high').status, 0);
  assert.equal(s.queue('enqueue', '--item', '7', '--spec-file', s.brief(), '--repo', 'id:r').status, 0);
  const [a, b] = s.calls();
  assert.match(a, /--model claude-code\/claude-sonnet-5-5 --effort high/);
  assert.doesNotMatch(b, /--model|--effort/);
  assert.match(b, /--repo id:r/);
});

test('effort without model is advised against; the worker launches without the effort', () => {
  const s = sandbox();
  const r = s.queue('enqueue', '--item', '6', '--spec-file', s.brief(), '--effort', 'high');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /--effort needs --model/);
  assert.equal(s.calls().length, 1);
});

test('new workers are Pi: --agent codex or claude is advised against and launches as asked', () => {
  for (const agent of ['codex', 'claude']) {
    const s = sandbox();
    const r = s.queue('enqueue', '--item', '6', '--spec-file', s.brief(), '--agent', agent);
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /new workers are pi/);
    assert.match(s.calls()[0], new RegExp(`--agent ${agent}`));
  }
});

test('a second worker on one item is advised against and queued; --new-thread is quiet', () => {
  const s = sandbox({ gate: 'hold' });
  assert.equal(s.queue('enqueue', '--item', '6', '--spec-file', s.brief()).status, 0);
  const r = s.queue('enqueue', '--item', '6', '--spec-file', s.brief('b.md'));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /already has a queued job/);
  const c = s.queue('enqueue', '--item', '6', '--spec-file', s.brief('c.md'), '--new-thread', 'unrelated');
  assert.equal(c.status, 0);
  assert.doesNotMatch(c.stderr, /already has/);
  assert.equal(s.readState('worker-queue.json').length, 3);
});

test('resume of a normal worker sends mail', () => {
  const s = sandbox();
  const r = s.queue('resume', '--dispatch', 'ctx_222222222222', '--spec-file', s.brief(), '--item', '9');
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls()[0], /orchestration send --to dispatch:ctx_222222222222/);
});

test('HOLD keeps the job queued with its resolved effort', () => {
  const s = sandbox({ gate: 'hold' });
  s.queue('enqueue', '--item', '5', '--spec-file', s.brief(), '--model', 'claude-code/claude-opus-5-5');
  assert.deepEqual(s.calls(), []);
  assert.equal(s.readState('worker-queue.json')[0].effort, 'medium');
});

test('spawn rate limit holds launches past the window maximum', () => {
  const s = sandbox({ env: { GOD_MAX_SPAWNS: '1' } });
  s.queue('enqueue', '--item', '5', '--spec-file', s.brief());
  const r = s.queue('enqueue', '--item', '6', '--spec-file', s.brief('b.md'));
  assert.match(r.stdout, /HOLD spawn rate/);
  assert.equal(s.calls().length, 1);
});

// ---------- legacy queue entries ----------

test('drain: legacy Opus job with no effort field launches at medium', () => {
  const s = sandbox();
  s.writeState('worker-queue.json', [{ kind: 'enqueue', item: '3', worktree: 'new-child', agent: 'pi', model: 'anthropic/claude-opus-5-5', specFile: s.brief(), target: 'local' }]);
  const r = s.queue('drain');
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls()[0], /--model anthropic\/claude-opus-5-5 --effort medium/);
  assert.deepEqual(s.readState('worker-queue.json'), []);
});

test('drain: legacy Opus job with effort high is advised against and launches as queued', () => {
  const s = sandbox();
  s.writeState('worker-queue.json', [
    { kind: 'enqueue', item: '3', worktree: 'new-child', agent: 'pi', model: 'claude-code/claude-opus-5-5', effort: 'high', specFile: s.brief() },
    { kind: 'enqueue', item: '4', worktree: 'new-child', agent: 'pi', model: null, specFile: s.brief('b.md') },
  ]);
  const r = s.queue('drain');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /item 3 launches anyway[\s\S]*effort medium/);
  assert.equal(s.calls().length, 2);
  assert.match(s.calls()[0], /--item 3 .*--effort high/);
  assert.match(s.calls()[1], /--item 4/);
  assert.deepEqual(s.readState('worker-queue.json'), []);
  assert.equal(s.readState('worker-queue.advisories.json')[0].item, '3');
});

test('drain: the live queue shape (legacy pi resume, model null) still resumes', () => {
  const s = sandbox();
  s.writeState('worker-queue.json', [{ kind: 'resume', dispatch: 'ctx_705c66846235', subject: 'x', item: '27', repo: null, worktree: 'new-child', agent: 'pi', model: null, specFile: s.brief(), target: 'local', enqueuedAt: '2026-11-27T15:26:51.523Z' }]);
  const r = s.queue('drain');
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls()[0], /send --to dispatch:ctx_705c66846235/);
});

test('drain: a launch claim left by a dead process is never launched again', () => {
  const s = sandbox();
  s.writeState('worker-queue.json', [{ kind: 'enqueue', item: '3', worktree: 'new-child', agent: 'pi', specFile: s.brief(), launching: { pid: 1, at: 'x' } }]);
  const r = s.queue('drain');
  assert.match(r.stderr, /UNCERTAIN item 3/);
  assert.deepEqual(s.calls(), []);
  assert.equal(s.readState('worker-queue.uncertain.json').length, 1);
});

// ---------- durable briefs (item 68) ----------

test('a brief under a temp directory is advised against at enqueue and still queued', () => {
  const s = sandbox({ gate: 'hold' });
  const f = join(s.fakeTmp, 'god-specs', 'x.md');
  mkdirSync(join(s.fakeTmp, 'god-specs'), { recursive: true });
  writeFileSync(f, 'brief');
  const r = s.queue('enqueue', '--item', '5', '--spec-file', f);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /ADVISORY[\s\S]*temporary directory/);
  assert.equal(s.readState('worker-queue.json').length, 1);
});

test('real /tmp and /private/tmp paths are flagged by the default temp list', async () => {
  const { briefProblem } = await import('../skill/god-review-gates/scripts/lib/io.mjs');
  const saved = process.env.GOD_EPHEMERAL_DIRS;
  delete process.env.GOD_EPHEMERAL_DIRS;
  try {
    for (const p of ['/tmp/god-specs/review-1.md', '/private/tmp/a.md', '/var/folders/xy/T/a.md']) assert.match(briefProblem(p), /temporary directory/, p);
  } finally { if (saved !== undefined) process.env.GOD_EPHEMERAL_DIRS = saved; }
});

test('a resume with a /tmp brief is advised against at enqueue too, and sent', () => {
  const s = sandbox();
  writeFileSync(join(s.fakeTmp, 'fix.md'), 'fix');
  const r = s.queue('resume', '--dispatch', 'ctx_222222222222', '--spec-file', join(s.fakeTmp, 'fix.md'));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /temporary directory/);
  assert.match(s.calls()[0], /send --to dispatch:ctx_222222222222/);
});

test('a missing or empty brief still stops enqueue (nothing to launch)', () => {
  const s = sandbox();
  assert.match(s.queue('enqueue', '--item', '5', '--spec-file', join(s.briefs, 'nope.md')).stderr, /does not exist/);
  assert.match(s.queue('enqueue', '--item', '5', '--spec-file', s.brief('empty.md', '  \n')).stderr, /is empty/);
  assert.deepEqual(s.calls(), []);
});

test('a brief that vanishes after enqueue fails once at drain: removed, named blocker on its Item, in the blocked report', () => {
  const s = sandbox({ gate: 'hold' });
  const f = s.brief('fix-42.md');
  assert.equal(s.queue('enqueue', '--item', '42', '--spec-file', f).status, 0);
  rmSync(f);
  const r = s.queue('drain');
  assert.equal(r.status, 1);
  assert.match(r.stderr, /BLOCKED item 42: brief .*fix-42.md does not exist/);
  assert.deepEqual(s.readState('worker-queue.json'), []);
  const comment = s.calls().find((c) => c.startsWith('bot item comment 42'));
  assert.ok(comment, s.callText());
  assert.match(comment, /Blocked: .*fix-42.md does not exist/);
  assert.equal(s.readState('blockers.json')[0].posted, true);
  // Second drain: nothing to fail again.
  assert.match(s.queue('drain').stdout, /Queue empty/);
  assert.equal(s.calls().filter((c) => c.startsWith('bot item comment')).length, 1);
  const rep = JSON.parse(s.run(BLOCKED, '--json').stdout);
  assert.equal(rep['42'][0].kind, 'blocker');
});

test('a legacy queued job with a /tmp brief is advised against at drain (it stays queued on HOLD) and the report still names it', () => {
  const s = sandbox({ gate: 'hold' });
  writeFileSync(join(s.fakeTmp, 'old.md'), 'x');
  s.writeState('worker-queue.json', [{ kind: 'enqueue', item: '30', worktree: 'new-child', agent: 'pi', specFile: join(s.fakeTmp, 'old.md') }]);
  const before = JSON.parse(s.run(BLOCKED, '--json').stdout);
  assert.equal(before['30'][0].kind, 'brief-missing');
  const r = s.queue('drain');
  assert.match(r.stderr, /ADVISORY[\s\S]*temporary directory/);
  assert.equal(s.readState('worker-queue.json').length, 1);
  assert.equal(s.readState('blockers.json'), null);
});

test('blocker is still recorded when the Item comment fails', () => {
  const s = sandbox({ gate: 'hold' });
  const f = s.brief('x.md');
  s.queue('enqueue', '--item', '42', '--spec-file', f);
  rmSync(f);
  writeFileSync(join(s.dir, 'comment-fails'), '');
  s.queue('drain');
  const b = s.readState('blockers.json')[0];
  assert.equal(b.posted, false);
  assert.match(s.run(BLOCKED).stdout, /Item comment not posted/);
});

// ---------- reviewer jobs ----------

test('reviewer: launches fresh pi + claude-code/claude-opus-5-5 medium in new-child and records round 1', () => {
  const s = sandbox();
  const { out } = buildSpec(s);
  const r = s.queue(...reviewerArgs(out));
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls()[0], /worker-start --item 34 --worktree new-child --agent pi --spec-file .* --repo name:nestle-vn --model claude-code\/claude-opus-5-5 --effort medium/);
  const rec = s.readState('rounds.json').prs[PR];
  assert.equal(rec.implementor.dispatch, IMPL);
  assert.deepEqual([rec.rounds[0].n, rec.rounds[0].kind, rec.rounds[0].status, rec.rounds[0].head], [1, 'full', 'launched', HEAD]);
  assert.match(rec.rounds[0].reviewerDispatch, /^ctx_0+1$/);
});

const negatives = [
  ['non-Opus model', ['--model', 'claude-code/claude-sonnet-5-5'], /must be Opus/],
  ['other Opus id', ['--model', 'anthropic/claude-opus-5-5'], /model must be claude-code\/claude-opus-5-5/],
  ['effort high', ['--effort', 'high'], /effort medium/],
  ['non-pi agent', ['--agent', 'codex'], /agent must be pi/],
  ['current worktree', ['--worktree', 'current'], /fresh worktree/],
  ['implementor worktree', ['--worktree', 'branch:feat/x'], /fresh worktree/],
  ['reused implementor terminal', ['--terminal', IMPL], /reuse a dispatch or terminal|equals the implementor/],
  ['same worker id as implementor', ['--dispatch', IMPL], /equals the implementor worker id/],
];
for (const [name, extra, re] of negatives) {
  test(`reviewer advised against (and queued): ${name}`, () => {
    const s = sandbox();
    const r = s.queue(...reviewerArgs(buildSpec(s).out, { extra }));
    assert.equal(r.status, 0, r.stderr);
    assert.match(r.stderr, /ADVISORY \(not blocked\)/);
    assert.match(r.stderr, re);
    assert.equal(s.calls().filter((c) => /worker-start/.test(c)).length, 1);
    assert.equal(s.readState('rounds.json').prs[PR].rounds.length, 1);
  });
}

test('reviewer advised against: resume', () => {
  const s = sandbox();
  const r = s.queue('resume', '--role', 'reviewer', '--dispatch', 'ctx_333333333333', '--spec-file', buildSpec(s).out, '--item', '34');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /cannot be resumed/);
});

test('reviewer advised against: hand-written spec without the v2 marker (launched, no round recorded)', () => {
  const s = sandbox();
  const r = s.queue(...reviewerArgs(s.brief()));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /v2 marker missing/);
  assert.match(r.stderr, /no review round recorded/);
  assert.equal(s.calls().filter((c) => /worker-start/.test(c)).length, 1);
  assert.equal(s.readState('rounds.json'), null);
});

test('reviewer advised against: spec built for another head', () => {
  const s = sandbox();
  const r = s.queue(...reviewerArgs(buildSpec(s, { head: HEAD2 }).out));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /marker does not match/);
});

test('stale head: a reviewer is advised against at drain when the PR head moved after enqueue, and launches anyway', () => {
  const s = sandbox({ gate: 'hold' });
  assert.equal(s.queue(...reviewerArgs(buildSpec(s).out)).status, 0);
  s.setGh(HEAD2);
  const env = s.env; env.GOD_SPAWN_GATE = join(s.dir, 'allow.sh');
  writeFileSync(env.GOD_SPAWN_GATE, '#!/bin/sh\necho ALLOW\n', { mode: 0o755 });
  const r = s.queue('drain');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /PR head moved/);
  assert.equal(s.calls().filter((c) => /worker-start/.test(c)).length, 1);
  assert.equal(s.readState('worker-queue.rejected.json'), null);
  const rec = s.readState('rounds.json').prs[PR];
  assert.equal(rec.rounds[0].status, 'launched');
});

test('a reviewer hand-edited in the queue file as Sonnet is advised against at drain and launches', () => {
  const s = sandbox();
  const spec = buildSpec(s).out;
  s.writeState('worker-queue.json', [{ kind: 'enqueue', role: 'reviewer', item: '34', worktree: 'new-child', agent: 'pi', model: 'claude-code/claude-sonnet-5-5', effort: 'medium',
    repo: 'name:nestle-vn', specFile: spec, pr: PR, head: HEAD, implementorDispatch: IMPL }]);
  const r = s.queue('drain');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /must be Opus/);
  assert.equal(s.calls().filter((c) => /worker-start/.test(c)).length, 1);
});

// ---------- original implementor routing (item 68) ----------

function mustFixRound1(s) {
  const l = launchReviewer(s);
  assert.equal(verify(s, writeManifest(s, l, { verdict: 'must-fix' })).status, 3);
  return join(s.state, 'findings', `Braise-Lab_nestle-vn_323_${HEAD}.md`);
}

test('findings resume to the recorded original implementor is accepted and sent', () => {
  const s = sandbox();
  const brief = mustFixRound1(s);
  const r = s.queue('resume', '--dispatch', IMPL, '--item', '34', '--spec-file', brief);
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls().at(-1), new RegExp(`send --to dispatch:${IMPL}`));
});

test('findings resume to another dispatch is advised against, and sent', () => {
  const s = sandbox();
  const brief = mustFixRound1(s);
  const r = s.queue('resume', '--dispatch', OTHER_IMPL, '--item', '34', '--spec-file', brief);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, new RegExp(`go to the original implementor ${IMPL}, not ${OTHER_IMPL}`));
});

test('findings brief copied elsewhere and sent to another dispatch is advised against (marker still read)', () => {
  const s = sandbox();
  const brief = mustFixRound1(s);
  const copy = s.brief('copy.md', readFileSync(brief, 'utf8'));
  const r = s.queue('resume', '--dispatch', OTHER_IMPL, '--spec-file', copy);
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /original implementor/);
});

test('a new implementor worker for the findings is advised against, and launched', () => {
  const s = sandbox();
  const brief = mustFixRound1(s);
  const r = s.queue('enqueue', '--item', '34', '--spec-file', brief, '--new-thread', 'fixes');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /review findings .* send it to the original implementor/);
});

test('a new worker naming a PR that already has an implementor is advised against, and launched', () => {
  const s = sandbox();
  launchReviewer(s);
  const r = s.queue('enqueue', '--item', '34', '--spec-file', s.brief(), '--pr', PR, '--new-thread', 'redo');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /already has implementor ctx_111111111111; a new implementor is refused/);
});

test('a reviewer naming a different implementor for a PR is advised against by spec.mjs and by the queue', async () => {
  const s = sandbox();
  mustFixRound1(s);
  s.setGh(HEAD2);
  const res = buildSpec(s, { head: HEAD2, impl: OTHER_IMPL });
  assert.match(res.r.stderr, /implemented by ctx_111111111111/);
  const { specMarker } = await import('../skill/god-review-gates/scripts/lib/policy.mjs');
  const forged = s.brief('forged.md', `${specMarker({ pr: PR, head: HEAD2, implementor: OTHER_IMPL, round: 2, kind: 'full', ui: false, uiSource: 'diff' })}\nreview\n`);
  const r = s.queue(...reviewerArgs(forged, { head: HEAD2, impl: OTHER_IMPL }));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /reviews and fixes stay with that implementor/);
});
