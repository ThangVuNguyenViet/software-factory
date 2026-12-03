import { strict as assert } from 'node:assert';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { derivedDisposition, parseUiReview, uiReviewFor } from './ui-review.mjs';

const SHA = 'f1f8da6c9909179d78fa6765bf8d8ed07252ef3e';
const script = fileURLToPath(new URL('./ui-review.mjs', import.meta.url));

function report(pairs, review) {
  const dir = mkdtempSync(join(tmpdir(), 'ui-review-'));
  mkdirSync(join(dir, 'pairs'));
  for (const pair of pairs) for (const side of ['before', 'after']) writeFileSync(join(dir, 'pairs', `${pair}-${side}.png`), '');
  if (review !== undefined) writeFileSync(join(dir, 'ui-review.md'), review);
  return dir;
}

// The review the owner would have needed on hackathon PR 732: "Save as note only" stacked under "Send to the bot".
const stackedButtons = `commit: ${SHA}
reviewer: independent
disposition: fix

**Blocking**

- inbox-open-question-question-chat: "Save as note only" sits in a column under "Send to the bot"; put both on one row, right-aligned, Send last.

**Notes**

- None.

**Pairs**

- inbox-open-question: ship
- inbox-open-question-question-chat: fix
`;

test('a report with no captures needs no UI review', () => {
  assert.deepEqual(uiReviewFor(report([]), SHA), { needed: false, reasons: [] });
});

test('captures with no ui-review.md are refused', () => {
  const result = uiReviewFor(report(['inbox']), SHA);
  assert.equal(result.missing, true);
  assert.match(result.reasons[0], /no ui-review.md for 1 captured screen/);
});

test('a well-formed review with a Blocking finding holds, and its disposition is fix', () => {
  const result = uiReviewFor(report(['inbox-open-question', 'inbox-open-question-question-chat'], stackedButtons), SHA);
  assert.deepEqual(result.reasons, []);
  assert.equal(result.disposition, 'fix');
  assert.equal(result.independent, true);
  assert.equal(result.blocking.length, 1);
});

test('a review of another commit, or one that skips a pair, is refused with both reasons', () => {
  const result = uiReviewFor(report(['inbox-open-question', 'inbox-open-question-question-chat', 'inbox-phone'], stackedButtons), 'abc123');
  assert.ok(result.reasons.some(reason => reason.includes(`reviews ${SHA}, not abc123`)));
  assert.ok(result.reasons.some(reason => reason.includes('no verdict for inbox-phone')));
});

test('a ship disposition over a Blocking finding is refused', () => {
  const result = uiReviewFor(report(['inbox-open-question', 'inbox-open-question-question-chat'], stackedButtons.replace('disposition: fix', 'disposition: ship')), SHA);
  assert.ok(result.reasons.some(reason => reason.includes('disposition is ship, but its findings give fix')));
});

test('recapture wins over fix, and None lines count as empty', () => {
  const review = parseUiReview(`commit: ${SHA}\nreviewer: independent\ndisposition: recapture\n\n**Blocking**\n\n- a: broken\n\n**Notes**\n\n- None.\n\n**Pairs**\n\n- a: fix\n- b: recapture\n`);
  assert.deepEqual(review.notes, []);
  assert.equal(derivedDisposition(review), 'recapture');
});

test('a same-context review must say why, and other reviewer values are refused', () => {
  assert.equal(parseUiReview('reviewer: same-context (no second reviewer in this harness)').problems.some(p => p.startsWith('reviewer')), false);
  assert.equal(parseUiReview('reviewer: same-context (no second reviewer in this harness)').independent, false);
  assert.ok(parseUiReview('reviewer: me').problems.some(problem => problem.startsWith('reviewer is "me"')));
});

test('the command warns with the reasons and exits 0 (advisory since 2026-12-03), also with the parsed review as JSON', () => {
  const bad = spawnSync(process.execPath, [script, '--report', report(['inbox']), '--commit', SHA], { encoding: 'utf8' });
  assert.equal(bad.status, 0);
  assert.match(bad.stderr, /no ui-review.md/);
  const good = spawnSync(process.execPath, [script, '--report', report(['inbox-open-question', 'inbox-open-question-question-chat'], stackedButtons), '--commit', SHA, '--json'], { encoding: 'utf8' });
  assert.equal(good.status, 0);
  assert.equal(JSON.parse(good.stdout).disposition, 'fix');
  assert.equal(spawnSync(process.execPath, [script], { encoding: 'utf8' }).status, 2);
});

test('a review carried by a main merge names its change, and is refused for another change (sf#320)', () => {
  const carried = `commit: ${SHA}\ncarried-from: ${'b'.repeat(40)}\nchange: c1\nreviewer: independent\ndisposition: ship\n\n**Blocking**\n\n- None.\n\n**Notes**\n\n- None.\n\n**Pairs**\n\n- a: ship\n`;
  assert.deepEqual(uiReviewFor(report(['a'], carried), SHA, 'c1').reasons, []);
  assert.ok(uiReviewFor(report(['a'], carried), SHA, 'c2').reasons.some(reason => reason.includes('carried for change c1, not c2')));
  assert.ok(parseUiReview(carried.replace('change: c1\n', '')).problems.some(problem => problem.startsWith('carried-from: without the change')));
});
