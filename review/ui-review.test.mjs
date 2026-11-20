import { strict as assert } from 'node:assert';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { carryUiReview, derivedDisposition, parseUiReview, uiPath, uiReviewFor } from './ui-review.mjs';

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

test('the command exits 1 with the reasons, and 0 with the parsed review as JSON', () => {
  const bad = spawnSync(process.execPath, [script, '--report', report(['inbox']), '--commit', SHA], { encoding: 'utf8' });
  assert.equal(bad.status, 1);
  assert.match(bad.stderr, /no ui-review.md/);
  const good = spawnSync(process.execPath, [script, '--report', report(['inbox-open-question', 'inbox-open-question-question-chat'], stackedButtons), '--commit', SHA, '--json'], { encoding: 'utf8' });
  assert.equal(good.status, 0);
  assert.equal(JSON.parse(good.stdout).disposition, 'fix');
  assert.equal(spawnSync(process.execPath, [script], { encoding: 'utf8' }).status, 2);
});

// sf#323: a merge of main that touches no screen keeps the UI review instead of capturing and reviewing again.
function checkout() {
  const repo = mkdtempSync(join(tmpdir(), 'ui-carry-'));
  const env = { ...process.env, GIT_AUTHOR_NAME: 't', GIT_AUTHOR_EMAIL: 't@t', GIT_COMMITTER_NAME: 't', GIT_COMMITTER_EMAIL: 't@t' };
  const git = (...args) => spawnSync('git', args, { cwd: repo, env, encoding: 'utf8' }).stdout.trim();
  const commit = (files, message) => {
    for (const [name, text] of Object.entries(files)) {
      mkdirSync(join(repo, name, '..'), { recursive: true });
      writeFileSync(join(repo, name), text);
    }
    git('add', '.');
    git('commit', '-qm', message);
    return git('rev-parse', 'HEAD');
  };
  git('init', '-q', '-b', 'main');
  commit({ 'ship.json': JSON.stringify({ ui: { globs: ['web/src/**/*.{tsx,css}'] } }), 'web/src/a.tsx': 'a', 'api/b.py': 'b' }, 'base');
  return { repo, git, commit };
}

function shipping(commit) {
  return `commit: ${commit}\nreviewer: independent\ndisposition: ship\n\n**Blocking**\n\n- None.\n\n**Notes**\n\n- None.\n\n**Pairs**\n\n- inbox: ship\n`;
}

test('a head that changed no UI file since the reviewed commit carries the review, and the page reads it for the head', () => {
  const { repo, commit } = checkout();
  const reviewed = commit({ 'web/src/a.tsx': 'a2' }, 'the PR');
  const dir = report(['inbox'], shipping(reviewed));
  const head = commit({ 'api/b.py': 'b2', 'web/src/a.test.ts': 'not ui' }, 'main merged in');
  assert.deepEqual(carryUiReview(dir, head, repo), { carried: true, from: reviewed });
  const review = uiReviewFor(dir, head);
  assert.deepEqual([review.reasons, review.commit, review.carriedFrom], [[], head, reviewed]);
  // Carried again, it names the commit before, never two carried-from lines.
  const next = commit({ 'api/b.py': 'b3' }, 'main again');
  assert.equal(carryUiReview(dir, next, repo).carried, true);
  assert.equal(readFileSync(join(dir, 'ui-review.md'), 'utf8').match(/^carried-from:/gm).length, 1);
  assert.equal(spawnSync('node', [script, '--report', dir, '--commit', next, '--carry', '--repo', repo]).status, 0);
});

test('a UI file changed, a rewritten head, or a review that does not ship carries nothing', () => {
  const { repo, git, commit } = checkout();
  const reviewed = commit({ 'web/src/a.tsx': 'a2' }, 'the PR');
  const dir = report(['inbox'], shipping(reviewed));
  const head = commit({ 'web/src/c.css': 'c' }, 'main changed a style');
  const refused = carryUiReview(dir, head, repo);
  assert.equal(refused.carried, false);
  assert.match(refused.why, /UI files changed since .*web\/src\/c\.css/);
  assert.equal(readFileSync(join(dir, 'ui-review.md'), 'utf8'), shipping(reviewed));
  const cli = spawnSync('node', [script, '--report', dir, '--commit', head, '--carry', '--repo', repo], { encoding: 'utf8' });
  assert.equal(cli.status, 1);
  assert.match(cli.stderr, /not carried/);
  git('reset', '-q', '--hard', 'HEAD~2');
  const rewritten = commit({ 'api/b.py': 'b2' }, 'rebased');
  assert.match(carryUiReview(dir, rewritten, repo).why, /does not descend/);
  const fixing = report(['inbox'], shipping(rewritten).replace('disposition: ship', 'disposition: fix').replace('- inbox: ship', '- inbox: fix'));
  assert.match(carryUiReview(fixing, rewritten, repo).why, /the review says fix/);
  assert.match(carryUiReview(dir, 'deadbeef', repo).why, /not a commit here/);
});

test('a change to what counts as UI or to the screens to capture, a renamed or oddly named UI file, or no ui.globs carries nothing', () => {
  const cases = [
    [{ 'ship.json': JSON.stringify({ ui: { globs: ['nothing/**'] } }), 'web/src/a.tsx': 'a3' }, /ship\.json ui changed/],
    [{ 'plans/screens.yaml': 'screens: [new]' }, /screens to capture changed: plans\/screens\.yaml/],
    [{ 'web/src/é.tsx': 'new' }, /UI files changed .*web\/src\/é\.tsx/],
    [{ 'web/src/.hidden/x.css': 'x' }, /UI files changed .*\.hidden/],
  ];
  for (const [files, refusal] of cases) {
    const { repo, commit } = checkout();
    const reviewed = commit({ 'web/src/a.tsx': 'a2' }, 'the PR');
    const dir = report(['inbox'], shipping(reviewed));
    assert.match(carryUiReview(dir, commit(files, 'main merged in'), repo).why, refusal);
  }
  const { repo, git, commit } = checkout();
  const reviewed = commit({ 'web/src/a.tsx': 'a2' }, 'the PR');
  const dir = report(['inbox'], shipping(reviewed));
  mkdirSync(join(repo, 'shared'));
  git('mv', 'web/src/a.tsx', 'shared/a.tsx');
  git('commit', '-qm', 'moved out of the UI folder');
  assert.match(carryUiReview(dir, git('rev-parse', 'HEAD'), repo).why, /UI files changed .*web\/src\/a\.tsx/);
  const empty = checkout();
  empty.commit({ 'ship.json': JSON.stringify({ ui: { globs: [] } }) }, 'no UI');
  const named = empty.commit({ 'api/b.py': 'b2' }, 'the PR');
  const noGlobs = report(['inbox'], shipping(named));
  assert.match(carryUiReview(noGlobs, empty.commit({ 'api/b.py': 'b3' }, 'main'), empty.repo).why, /names no ui\.globs/);
});

test('a carry to HEAD writes the full sha, never the moving name', () => {
  const { repo, git, commit } = checkout();
  const reviewed = commit({ 'web/src/a.tsx': 'a2' }, 'the PR');
  const dir = report(['inbox'], shipping(reviewed));
  const head = commit({ 'api/b.py': 'b2' }, 'main merged in');
  assert.equal(carryUiReview(dir, 'HEAD', repo).carried, true);
  assert.match(readFileSync(join(dir, 'ui-review.md'), 'utf8'), new RegExp(`^commit: ${head}$`, 'm'));
  assert.equal(git('rev-parse', 'HEAD'), head);
});

test('a glob that does not read counts every path as UI rather than throwing', () => {
  assert.equal(uiPath('api/b.py', 'web/{a,b'), true);
  assert.equal(uiPath('api/b.py', 'web/[z-a].tsx'), true);
});
