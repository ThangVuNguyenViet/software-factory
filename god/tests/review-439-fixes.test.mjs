// Fixes from the independent review of #439 at 66dc379 (reviewer scenarios S4, S5, S9 and the P3 notes).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  HEAD, HEAD2, IMPL, NEEDS_YOU, OTHER_IMPL, PACK, PR, SKILL, buildSpec, launchReviewer, sandbox, showJson, verify, writeManifest,
} from './helpers.mjs';
import { linkedPrs } from '../skill/god-review-gates/scripts/lib/items.mjs';

const FINDINGS = (s) => join(s.state, 'findings', `Braise-Lab_nestle-vn_323_${HEAD}.md`);
function mustFixRound1(s) {
  const l = launchReviewer(s);
  assert.equal(verify(s, writeManifest(s, l, { verdict: 'must-fix' })).status, 3);
  return l;
}
// The findings brief with the god-findings marker removed, the way GOD might rewrite or summarise it.
const stripped = (s) => s.brief('fixes-rewritten.md', readFileSync(FINDINGS(s), 'utf8').replace(/<!-- god-findings[^>]*-->\n/, ''));

// ---------- P1, S5: the binding, not only the marker ----------

test('S5: a findings brief without its marker resumed to another dispatch on the Item is advised against (and sent)', () => {
  const s = sandbox();
  mustFixRound1(s);
  const r = s.queue('resume', '--dispatch', OTHER_IMPL, '--item', '34', '--spec-file', stripped(s));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, new RegExp(`item 34 has implementor binding ${PR.replace('#', '#')} -> ${IMPL}; fixes go only there, not to ${OTHER_IMPL}`));
  assert.match(s.callText(), new RegExp(`send --to dispatch:${OTHER_IMPL}`));
});

test('S5: the same stripped brief to the original implementor is sent', () => {
  const s = sandbox();
  mustFixRound1(s);
  const r = s.queue('resume', '--dispatch', IMPL, '--item', '34', '--spec-file', stripped(s));
  assert.equal(r.status, 0, r.stderr);
  assert.match(s.calls().at(-1), new RegExp(`send --to dispatch:${IMPL}`));
});

test('S5: a new worker on the Item is advised against even with --new-thread and no --pr (and launched)', () => {
  const s = sandbox();
  mustFixRound1(s);
  const r = s.queue('enqueue', '--item', '34', '--spec-file', stripped(s), '--new-thread', 'fixes in a fresh worker');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /item 34 has implementor binding .*; resume that implementor/);
});

test('S5: --not-fixes lets unrelated work on the Item through quietly; a marked findings brief is still advised against', () => {
  const s = sandbox();
  mustFixRound1(s);
  const research = s.queue('resume', '--dispatch', OTHER_IMPL, '--item', '34', '--spec-file', s.brief('research.md', 'Collect peer screens.\n'), '--not-fixes', 'research for the next ticket');
  assert.equal(research.status, 0, research.stderr);
  assert.doesNotMatch(research.stderr, /ADVISORY/);
  const marked = s.queue('resume', '--dispatch', OTHER_IMPL, '--item', '34', '--spec-file', FINDINGS(s), '--not-fixes', 'trying');
  assert.equal(marked.status, 0, marked.stderr);
  assert.match(marked.stderr, /go to the original implementor/);
  const newWorker = s.queue('enqueue', '--item', '34', '--spec-file', s.brief('r2.md', 'Draft the explainer.\n'), '--new-thread', 'explainer', '--not-fixes', 'explainer page');
  assert.equal(newWorker.status, 0, newWorker.stderr);
});

test('S5: resuming a reviewer dispatch is advised against, with or without --not-fixes', () => {
  const s = sandbox();
  const l = mustFixRound1(s);
  const r = s.queue('resume', '--dispatch', l.ctx, '--item', '34', '--spec-file', s.brief('again.md', 'Look again.\n'), '--not-fixes', 'x');
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /is a reviewer; reviewers are never resumed/);
});

test('S5: Items with no recorded implementor keep the old resume behaviour', () => {
  const s = sandbox();
  mustFixRound1(s);
  assert.equal(s.queue('resume', '--dispatch', OTHER_IMPL, '--item', '77', '--spec-file', s.brief('other.md', 'Next step.\n')).status, 0);
});

// ---------- P2, S9: no abandon of a reviewer that finished ----------

test('S9: abandoning a finished reviewer is advised against and goes ahead (no manifest, or one that verifies)', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const plain = s.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'skip it');
  assert.equal(plain.status, 0, plain.stderr);
  assert.match(plain.stderr, /finished; its manifest was not verified/);
  assert.equal(s.readState('rounds.json').prs[PR].rounds[0].status, 'incomplete');
  const s2 = sandbox();
  const l2 = launchReviewer(s2);
  const m = writeManifest(s2, l2, { verdict: 'must-fix' });
  const withManifest = s2.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'skip it', '--manifest', m);
  assert.equal(withManifest.status, 0, withManifest.stderr);
  assert.match(withManifest.stderr, /a manifest that verifies/);
  // The round is uncounted, so the next head is still round 1.
  s2.setGh(HEAD2);
  assert.match(readFileSync(buildSpec(s2, { head: HEAD2 }).out, 'utf8'), /round=1 kind=full/);
  assert.ok(l && l2);
});

test('S9: a finished reviewer whose manifest verify cannot record can be abandoned, uncounted, with the manifest recorded', () => {
  const s = sandbox();
  const l = launchReviewer(s);
  const m = writeManifest(s, l, { mutate: (x) => { x.verdict = 'maybe'; } });
  assert.equal(verify(s, m).status, 1);
  const r = s.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'manifest incomplete', '--manifest', m);
  assert.equal(r.status, 0, r.stderr);
  const round = s.readState('rounds.json').prs[PR].rounds[0];
  assert.equal(round.status, 'incomplete');
  assert.match(round.refusedManifest.problems.join(), /verdict/);
});

test('S9: a finished reviewer with --no-manifest abandons quietly; a failed reviewer abandons as before', () => {
  const s = sandbox();
  launchReviewer(s);
  assert.equal(s.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'wrote nothing', '--no-manifest').status, 0);
  const s2 = sandbox();
  launchReviewer(s2);
  s2.setShow(showJson({ outcome: 'failed', status: 'failed' }));
  assert.equal(s2.gate('abandon', '--pr', PR, '--round', '1', '--reason', 'crashed').status, 0);
});

// ---------- P2, S4: --no-pr needs an Item with no PR ----------

const page = (s) => { const f = join(s.dir, 'plan.md'); writeFileSync(f, '# plan'); return f; };

test('S4: --no-pr on an Item that links a PR that never went through the queue is advised against, and the card is set', () => {
  const s = sandbox();
  s.setItem(90, [{ kind: 'pr', ref: 'Braise-Lab/nestle-vn#350' }]);
  const r = s.run(NEEDS_YOU, '--item', '90', '--ask', 'Merge?', '--no-pr', '--file', page(s));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /item 90 links PR Braise-Lab\/nestle-vn#350/);
  assert.match(s.callText(), /needs-you/);
});

test('S4: --no-pr on an Item that links a GitHub pull URL is advised against', () => {
  const s = sandbox();
  s.setItem(91, [{ kind: 'url', ref: 'https://github.com/Braise-Lab/nestle-vn/pull/351' }]);
  assert.match(s.run(NEEDS_YOU, '--item', '91', '--ask', 'Go?', '--no-pr', '--file', page(s)).stderr, /links PR Braise-Lab\/nestle-vn#351/);
});

test('S4: --no-pr when the Item cannot be read is advised against, and the card is set', () => {
  const s = sandbox();
  writeFileSync(join(s.dir, 'item-show-fails'), '');
  const r = s.run(NEEDS_YOU, '--item', '92', '--ask', 'Go?', '--no-pr', '--file', page(s));
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stderr, /could not read item 92's links/);
});

test('S4: --no-pr for an Item with only non-PR links posts the card', () => {
  const s = sandbox();
  s.setItem(93, [{ kind: 'dispatch', ref: 'ctx_aaaaaaaaaaaa' }, { kind: 'url', ref: 'https://example.com/plan' }]);
  assert.equal(s.run(NEEDS_YOU, '--item', '93', '--ask', 'Go?', '--no-pr', '--file', page(s)).status, 0);
  assert.match(s.callText(), /bot item set 93 --status needs-you/);
});

test('linkedPrs reads pr links, nested pr refs and pull URLs only under links', () => {
  assert.deepEqual(linkedPrs({ result: { item: { description: 'see https://github.com/a/b/pull/1', links: [{ pr: { ref: 'c/d#2' } }, { kind: 'url', ref: 'https://github.com/e/f/pull/3' }] } } }), ['c/d#2', 'e/f#3']);
});

// ---------- P3 ----------

test('P3: report.mjs on a fresh state folder prints no approvals gather error', () => {
  const s = sandbox();
  const fx = join(s.dir, 'fixture');
  mkdirSync(join(fx, 'gh'), { recursive: true });
  writeFileSync(join(fx, 'items.json'), JSON.stringify({ result: { items: [] } }));
  writeFileSync(join(fx, 'work.json'), JSON.stringify({ result: { items: [] } }));
  writeFileSync(join(fx, 'queue.txt'), 'Queued jobs: 0\n');
  const env = { ...s.env, GOD_STATE_DIR: join(s.dir, 'fresh-state-never-written') };
  const r = spawnSync('node', [join(SKILL, 'report.mjs'), '--text', '--fixture', fx], { env, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  assert.doesNotMatch(r.stdout, /Gather errors|ENOENT/);
});

test('P3: cutover step 4 copies only the state files that exist', () => {
  const doc = readFileSync(join(PACK, 'docs', 'cutover.md'), 'utf8');
  const block = /4\. \*\*Import the queue\.\*\*[\s\S]*?```sh\n([\s\S]*?)```/.exec(doc)[1];
  const s = sandbox();
  const home = join(s.dir, 'home');
  const live = join(home, '.orca', 'bots', 'god', 'state');
  const dest = join(home, 'Library', 'Application Support', 'god-gates', 'state');
  mkdirSync(live, { recursive: true });
  mkdirSync(dest, { recursive: true });
  for (const f of ['worker-queue.json', 'worker-queue.rejected.json', 'spawn-log.json']) writeFileSync(join(live, f), '[]');
  const r = spawnSync('/bin/sh', ['-ec', block], { env: { ...process.env, HOME: home }, encoding: 'utf8' });
  assert.equal(r.status, 0, r.stderr);
  assert.match(r.stdout, /skip worker-queue.uncertain.json/);
  assert.equal(readFileSync(join(dest, 'worker-queue.json'), 'utf8'), '[]');
});

test('P3: the ship.json step runs only when god/ changes', () => {
  const ship = JSON.parse(readFileSync(join(PACK, '..', 'ship.json'), 'utf8'));
  const step = ship.steps.find((x) => x.name === 'GOD gate pack');
  assert.deepEqual(step.paths, ['god/']);
});

