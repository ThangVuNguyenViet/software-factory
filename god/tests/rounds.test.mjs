// The review round counter (item 68): implement -> round 1 -> fixes by the same implementor -> round 2 -> only a
// verified Must-Fix loops past round 2 as a re-verify; the cap is never approval; a card needs an approval of the live head.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  ASSEMBLE, BLOCKED, CHECK, HEAD, HEAD2, HEAD3, HEAD4, IMPL, NEEDS_YOU, PR, approvedPath, buildSpec, launchReviewer, reviewerArgs, sandbox, showJson, verify, writeManifest,
} from './helpers.mjs';
import { planNext } from '../skill/god-review-gates/scripts/lib/rounds.mjs';

const mf = (id, extra = {}) => ({ id, where: 'a.ts:1', what: `${id} broken`, seen: 'pnpm test', ...extra });
const rec = (s) => s.readState('rounds.json').prs[PR];

function roundMustFix(s, head, ids) {
  const l = launchReviewer(s, { head });
  const r = verify(s, writeManifest(s, l, { head, verdict: 'must-fix', mustFix: ids.map((i) => mf(i)) }));
  assert.equal(r.status, 3, r.stderr);
  return l;
}

test('counter persists rounds per PR: round 1 must-fix, round 2 approve', () => {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  const l2 = launchReviewer(s, { head: HEAD2 });
  assert.deepEqual([l2.round, l2.kind], [2, 'full']);
  assert.equal(verify(s, writeManifest(s, l2, { head: HEAD2 })).status, 0);
  assert.deepEqual(rec(s).rounds.map((r) => [r.n, r.kind, r.status]), [[1, 'full', 'must-fix'], [2, 'full', 'approve']]);
  assert.notEqual(rec(s).rounds[0].reviewerDispatch, rec(s).rounds[1].reviewerDispatch);
});

test('a round in flight is advised against for another reviewer for the PR (the spec is still built)', () => {
  const s = sandbox();
  launchReviewer(s);
  s.setGh(HEAD2);
  const r = buildSpec(s, { head: HEAD2 });
  assert.match(r.r.stderr, /round 1 for head aaaaaaaa is still launched/);
});

test('abandon marks a round incomplete when its reviewer failed; it is not counted', () => {
  const s = sandbox();
  launchReviewer(s);
  s.setShow(showJson({ outcome: 'failed', status: 'failed' }));
  const a = s.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'reviewer crashed');
  assert.equal(a.status, 0, a.stderr);
  const l = launchReviewer(s);
  assert.equal(l.round, 1);
});

test('the same head being reviewed twice after an approval or a Must-Fix is advised against, not refused', () => {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  assert.match(buildSpec(s).r.stderr, /found Must-Fix at head aaaaaaaa; send the findings to implementor ctx_111111111111/);
  const s2 = sandbox();
  const l = launchReviewer(s2);
  verify(s2, writeManifest(s2, l));
  assert.match(buildSpec(s2).r.stderr, /already approved head/);
});

test('past round 2 with no open Must-Fix: the cap is advised, nothing refuses, and the cap is not approval', () => {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  const l2 = launchReviewer(s, { head: HEAD2 });
  assert.equal(verify(s, writeManifest(s, l2, { head: HEAD2 })).status, 0);
  // The implementor pushes again after the round-2 approval.
  s.setGh(HEAD3);
  const spec = buildSpec(s, { head: HEAD3 });
  assert.match(spec.r.stderr, /review cap reached: the round 2 approval covers bbbbbbbb, not cccccccc[\s\S]*The cap is not approval/);
  // A hand-built v2 spec claiming round 3 is advised against by the queue as well, and queued.
  const forged = s.brief('r3.md', `<!-- god-review-spec v2 pr=${PR} head=${HEAD3} implementor=${IMPL} round=3 kind=full ui=no ui-source=diff mustfix=- -->\nreview\n`);
  const q = s.queue(...reviewerArgs(forged, { head: HEAD3 }));
  assert.equal(q.status, 0, q.stderr);
  assert.match(q.stderr, /ADVISORY[\s\S]*review cap reached/);
  // The old approval does not make the new head merge-ready.
  const out = join(s.dir, 'a.md');
  writeFileSync(join(s.dir, 'd.md'), '# x\n{{review:block}}\n');
  assert.match(s.run(ASSEMBLE, '--approval', approvedPath(s, HEAD2), '--draft', join(s.dir, 'd.md'), '--out', out).stderr, /stale approval/);
});

function afterTwoMustFixRounds() {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  roundMustFix(s, HEAD2, ['MF2', 'MF3']);
  s.setGh(HEAD3);
  return s;
}

test('past round 2 with a verified Must-Fix: a re-verify of those ids is the plan', () => {
  const s = afterTwoMustFixRounds();
  const { out } = buildSpec(s, { head: HEAD3 });
  const t = readFileSync(out, 'utf8');
  assert.match(t, /round=3 kind=reverify ui=no ui-source=diff mustfix=MF2,MF3/);
  assert.match(t, /This is a Must-Fix re-verify, not a full review/);
  assert.match(t, /`MF2` a.ts:1: MF2 broken/);
  const q = s.queue(...reviewerArgs(out, { head: HEAD3 }));
  assert.equal(q.status, 0, q.stderr);
  assert.doesNotMatch(q.stderr, /ADVISORY/);
  assert.match(q.stdout, /round 3 reverify/);
});

test('past round 2 with a verified Must-Fix: a re-verify spec adding an id that is not open is advised against, and queued', () => {
  const s = afterTwoMustFixRounds();
  const forged = s.brief('rv.md', `<!-- god-review-spec v2 pr=${PR} head=${HEAD3} implementor=${IMPL} round=3 kind=reverify ui=no ui-source=diff mustfix=MF2,MF9 -->\nx\n`);
  const q = s.queue(...reviewerArgs(forged, { head: HEAD3 }));
  assert.equal(q.status, 0, q.stderr);
  assert.match(q.stderr, /MF9, which are not open Must-Fix/);
  assert.match(q.stdout, /round 3 reverify/);
});

test('past round 2 with a verified Must-Fix: a full-review spec for round 3 is advised against, and queued', () => {
  const s = afterTwoMustFixRounds();
  const full = s.brief('full.md', `<!-- god-review-spec v2 pr=${PR} head=${HEAD3} implementor=${IMPL} round=3 kind=full ui=no ui-source=diff mustfix=- -->\nx\n`);
  const q = s.queue(...reviewerArgs(full, { head: HEAD3 }));
  assert.equal(q.status, 0, q.stderr);
  assert.match(q.stderr, /the next round is 3 \(reverify\)/);
});

test('re-verify: approve needs every Must-Fix reported fixed; a not-fixed one loops again as re-verify', () => {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  roundMustFix(s, HEAD2, ['MF2', 'MF3']);
  const l3 = launchReviewer(s, { head: HEAD3 });
  assert.equal(l3.kind, 'reverify');
  // Missing report for MF3 is advised against (verify still records the verdict).
  const miss = verify(s, writeManifest(s, l3, { head: HEAD3, reverify: [{ id: 'MF2', result: 'fixed', seen: 'test passes' }] }));
  assert.equal(miss.status, 0, miss.stderr);
  assert.match(miss.stderr, /does not report Must-Fix MF3/);
  // not-fixed but approve is advised against.
  const lie = verify(s, writeManifest(s, l3, { head: HEAD3, reverify: [{ id: 'MF2', result: 'fixed', seen: 'ok' }, { id: 'MF3', result: 'not-fixed', seen: 'still fails' }] }));
  assert.match(lie.stderr, /MF3 is not-fixed but is not listed in mustFix|cannot approve/);
  // MF3 not fixed -> must-fix round 3 -> round 4 re-verifies MF3 only.
  const r3 = verify(s, writeManifest(s, l3, { head: HEAD3, verdict: 'must-fix', mustFix: [mf('MF3')],
    reverify: [{ id: 'MF2', result: 'fixed', seen: 'ok' }, { id: 'MF3', result: 'not-fixed', seen: 'still fails' }] }));
  assert.equal(r3.status, 3, r3.stderr);
  assert.match(readFileSync(join(s.state, 'findings', `Braise-Lab_nestle-vn_323_${HEAD3}.md`), 'utf8'), /next reviewer only re-verifies/);
  const l4 = launchReviewer(s, { head: HEAD4 });
  assert.deepEqual([l4.round, l4.kind], [4, 'reverify']);
  assert.deepEqual(rec(s).rounds.at(-1).verifies, ['MF3']);
  const ok = verify(s, writeManifest(s, l4, { head: HEAD4, reverify: [{ id: 'MF3', result: 'fixed', seen: 'passes' }] }));
  assert.equal(ok.status, 0, ok.stderr);
  assert.equal(JSON.parse(readFileSync(approvedPath(s, HEAD4), 'utf8')).kind, 'reverify');
});

test('Should-Fix never reopens review and is collected across rounds onto the final approval', () => {
  const s = sandbox();
  const l1 = launchReviewer(s);
  verify(s, writeManifest(s, l1, { verdict: 'must-fix', mustFix: [mf('MF1')], shouldFix: [{ where: 'b.ts:2', what: 'rename x', priority: 'P3' }] }));
  const l2 = launchReviewer(s, { head: HEAD2 });
  assert.equal(verify(s, writeManifest(s, l2, { head: HEAD2, shouldFix: [{ where: 'c.ts:5', what: 'log less', priority: 'P2' }, { where: 'b.ts:2', what: 'rename x', priority: 'P3' }] })).status, 0);
  const ap = JSON.parse(readFileSync(approvedPath(s, HEAD2), 'utf8'));
  assert.deepEqual(ap.shouldFix.map((x) => `${x.priority} ${x.what}`), ['P3 rename x', 'P2 log less']);
  // A Should-Fix-only push after round 2 gets no third reviewer.
  s.setGh(HEAD3);
  assert.match(buildSpec(s, { head: HEAD3 }).r.stderr, /review cap reached/);
});

test('merge-ready: a card advises when its approval is not the last counted round\'s, even at the live head (the card is set anyway)', () => {
  const s = sandbox();
  const l1 = launchReviewer(s);
  verify(s, writeManifest(s, l1));
  const d = join(s.dir, 'd.md');
  writeFileSync(d, '# x\n{{review:block}}\n');
  const out = join(s.dir, 'a.md');
  assert.equal(s.run(ASSEMBLE, '--approval', approvedPath(s), '--draft', d, '--out', out).status, 0);
  assert.equal(s.run(CHECK, '--approval', approvedPath(s), '--artifact', out).status, 0);
  // Someone hand-edits the counter to add a later Must-Fix round at the same head: the card is advised against.
  const st = s.readState('rounds.json');
  st.prs[PR].rounds.push({ n: 2, kind: 'full', head: HEAD, status: 'must-fix', mustFix: [mf('MF9')], shouldFix: [] });
  s.writeState('rounds.json', st);
  const c = s.run(NEEDS_YOU, '--item', '34', '--ask', 'Merge?', '--file', out, '--approval', approvedPath(s));
  assert.equal(c.status, 0, c.stderr);
  assert.match(c.stderr, /not merge-ready: round 2 returned must-fix/);
});

test('merge-ready: no card while a review round is in flight', () => {
  const s = sandbox();
  const l1 = launchReviewer(s);
  verify(s, writeManifest(s, l1));
  const st = s.readState('rounds.json');
  st.prs[PR].rounds.push({ n: 2, kind: 'full', head: HEAD2, status: 'launched', mustFix: [], shouldFix: [] });
  s.writeState('rounds.json', st);
  const d = join(s.dir, 'd.md');
  writeFileSync(d, '# x\n{{review:block}}\n');
  const r = s.run(ASSEMBLE, '--approval', approvedPath(s), '--draft', d, '--out', join(s.dir, 'a.md'));
  assert.match(r.stderr, /a review round is still in flight/);
});

test('implementor is recorded once; replacing it warns and records the new one', () => {
  const s = sandbox();
  assert.equal(s.gate('implementor', '--pr', PR, '--dispatch', IMPL, '--item', '34').status, 0);
  const r = s.gate('implementor', '--pr', PR, '--dispatch', 'ctx_999999999999');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /already has implementor ctx_111111111111/);
  assert.equal(rec(s).implementor.dispatch, 'ctx_999999999999');
});

test('rounds prints the counter', () => {
  const s = sandbox();
  roundMustFix(s, HEAD, ['MF1']);
  assert.match(s.gate('rounds', '--pr', PR).stdout, /round 1 full @aaaaaaaa must-fix by ctx_\w+ must-fix MF1/);
});

test('blocked report: in flight, awaiting the implementor, cap reached', () => {
  const s = sandbox();
  launchReviewer(s);
  assert.match(s.run(BLOCKED).stdout, /item 34\n  review-in-flight: .*round 1 \(full\)/);
  const s2 = sandbox();
  roundMustFix(s2, HEAD, ['MF1']);
  assert.match(s2.run(BLOCKED).stdout, /awaiting-fix: .*Must-Fix MF1: waiting on implementor ctx_111111111111/);
});

test('planNext is pure: two full rounds then re-verify or refusal', () => {
  const r = (n, status, head, mustFix = []) => ({ n, kind: n <= 2 ? 'full' : 'reverify', head, status, mustFix: mustFix.map((id) => ({ id })) });
  assert.deepEqual(planNext({ pr: PR, rounds: [] }, HEAD), { round: 1, kind: 'full', mustFix: [] });
  assert.deepEqual(planNext({ pr: PR, rounds: [r(1, 'must-fix', HEAD, ['A'])] }, HEAD2), { round: 2, kind: 'full', mustFix: [] });
  assert.deepEqual(planNext({ pr: PR, rounds: [r(1, 'must-fix', HEAD, ['A']), r(2, 'must-fix', HEAD2, ['B'])] }, HEAD3), { round: 3, kind: 'reverify', mustFix: ['B'] });
  const capped = planNext({ pr: PR, rounds: [r(1, 'must-fix', HEAD, ['A']), r(2, 'approve', HEAD2)] }, HEAD3);
  assert.ok(capped.problems);
  // advisory since 2026-12-03: the round it would have been is returned next to the problems
  assert.deepEqual([capped.round, capped.kind], [3, 'full']);
  // incomplete and rejected rounds are not counted
  assert.deepEqual(planNext({ pr: PR, rounds: [{ ...r(1, 'incomplete', HEAD) }, { ...r(1, 'rejected', HEAD) }] }, HEAD2), { round: 1, kind: 'full', mustFix: [] });
});
