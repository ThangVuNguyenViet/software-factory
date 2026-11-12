import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { BODY_LIMIT, MARKER, findings, mermaidProblem, reviewSection, reviewedStatus, screenPairs, statusDescription, withReview } from './publish.mjs';
import { pageCommits, pageProblem } from './stamp.mjs';

const script = fileURLToPath(new URL('./publish.mjs', import.meta.url));
const commit = 'd5e9beb061ae109f1c49cef51f7ca44c83a074de';
const request = { pr: '38', commit };
const section = (overrides = {}) => reviewSection({
  request,
  local: '/work/.git/ship-report-files/review.html',
  pairs: [{ screen: 'inbox', before: 'inbox-before.png', after: 'inbox-after.png' }],
  urls: { 'inbox-before.png': 'https://github.com/o/r/blob/c1/pr-38/x/inbox-before.png?raw=true', 'inbox-after.png': 'https://github.com/o/r/blob/c1/pr-38/x/inbox-after.png?raw=true' },
  system: '## Who answers\n\n```mermaid\nflowchart LR\n  a --> b\n```\n',
  design: '',
  review: null,
  notes: '# Review\n\n**Blocking**\n\n- None.\n',
  gate: { ok: true, commit, steps: [{ step: 'tests', exitCode: 0 }, { step: 'lint', skipped: true }] },
  ...overrides,
});

test('only screens with both a before and an after image become pairs', () => {
  assert.deepEqual(screenPairs(['a-before.png', 'a-after.png', 'b-before.png', 'notes.txt']), [{ screen: 'a', before: 'a-before.png', after: 'a-after.png' }]);
});

test('the PR description is the review: full commit, the local page, Merge to ship, images inline, graphs, checks', () => {
  const text = section();
  assert.match(text, new RegExp(`This review shows commit \`${commit}\`\\. Its page is the local file \`/work/\\.git/ship-report-files/review\\.html\``));
  assert.match(text, /\*\*To ship:\*\* press \*\*Merge\*\* on this PR\. \*\*For changes:\*\* request changes in a review, or comment on this PR\./);
  assert.match(text, /<img src="https:\/\/github\.com\/o\/r\/blob\/c1\/pr-38\/x\/inbox-before\.png\?raw=true" width="420">/);
  assert.match(text, /### What changes behind the screen\n## Who answers\n\n```mermaid\nflowchart LR/);
  assert.match(text, /Ship gate: passed on `d5e9beb06` \(tests\)\./);
  assert.match(text, /### Review findings\n\*\*Blocking\*\*/);
  assert.doesNotMatch(text, /revert/i);
});

test('the description links only to GitHub and names no provider or agent', () => {
  const text = section();
  const links = [...text.matchAll(/https?:\/\/[^\s)"]+/g)].map(([url]) => url);
  assert.ok(links.every((url) => url.startsWith('https://github.com/')), links.join(' '));
  assert.doesNotMatch(text, /claude|codex|cursor|artifact/i);
});

test('a review with nothing to look at says so', () => {
  assert.match(section({ pairs: [], system: '' }), /This review has no image and no graph/);
});

test('the code review of another commit is not shown as this one\'s', () => {
  assert.match(findings({ commit: 'f'.repeat(40), verdict: 'approved' }, '', commit), /has not reached `d5e9beb06`/);
  assert.match(findings({ commit, verdict: 'approved', body: 'Looks right.' }, '', commit), /approved this commit\.\n\nLooks right\./);
});

test('the status names the full commit, fits 140 characters, and goes only on an open PR still at that commit', () => {
  assert.ok(statusDescription(commit).includes(commit) && statusDescription(commit).length <= 140);
  assert.equal(reviewedStatus({ state: 'OPEN', headRefOid: commit }, commit), 'success');
  assert.match(reviewedStatus({ state: 'OPEN', headRefOid: 'f'.repeat(40) }, commit), /moved on/);
  assert.match(reviewedStatus({ state: 'MERGED', headRefOid: commit }, commit), /merged/);
});

test('the review replaces the last one and keeps what was written above it', () => {
  const first = withReview('Closes #35.\n\n- Adds X.', section());
  assert.ok(first.startsWith(`Closes #35.\n\n- Adds X.\n\n${MARKER}`));
  const second = withReview(first, section({ pairs: [] }));
  assert.equal(second.split(MARKER).length, 2);
  assert.doesNotMatch(second, /<img/);
  assert.throws(() => withReview('', 'x'.repeat(BODY_LIMIT + 1)), /GitHub takes/);
});

test('a page shows a commit only through its stamp', () => {
  assert.deepEqual(pageCommits(`<meta name="ship-review" content="commit=${commit} inputs=ab">\nCommit \`${commit.slice(0, 9)}\``), [commit, commit.slice(0, 9)]);
  const dir = mkdtempSync(join(tmpdir(), 'ship-stamp-'));
  try {
    writeFileSync(join(dir, 'ok.html'), `<meta name="pr-head" content="${commit}">`);
    writeFileSync(join(dir, 'old.html'), `<meta name="pr-head" content="${'a'.repeat(40)}">`);
    writeFileSync(join(dir, 'bare.html'), '<h1>Review</h1>');
    assert.equal(pageProblem(join(dir, 'ok.html'), commit), null);
    assert.match(pageProblem(join(dir, 'old.html'), commit), /shows commit aaaaaaaaa, not d5e9beb06/);
    assert.match(pageProblem(join(dir, 'bare.html'), commit), /names no commit/);
    assert.match(pageProblem(join(dir, 'none.html'), commit), /is missing/);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test('a description whose Mermaid does not parse is refused; a checkout without the parser lets it through', () => {
  const dir = mkdtempSync(join(tmpdir(), 'ship-mermaid-'));
  try {
    const fails = join(dir, 'fails');
    writeFileSync(fails, '#!/bin/sh\necho "body.md:12: Parse error on line 3" >&2\nexit 1\n');
    chmodSync(fails, 0o755);
    assert.match(mermaidProblem('```mermaid\nstateDiagram-v2\n a --> b: x; y\n```', fails), /Parse error on line 3/);
    assert.equal(mermaidProblem('```mermaid\nflowchart LR\n```', join(dir, 'absent')), null);
    assert.equal(mermaidProblem('no graph', fails), null);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

function checkout({ page }) {
  const root = mkdtempSync(join(tmpdir(), 'ship-publish-repo-'));
  const run = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' }).trim();
  run('init', '-q', '-b', 'main');
  run('remote', 'add', 'origin', 'git@github.com:acme/widgets.git');
  writeFileSync(join(root, 'ship.json'), JSON.stringify({ review: { page: 'page.html', build: 'make review' } }));
  const report = join(root, 'report');
  mkdirSync(join(report, 'pairs'), { recursive: true });
  writeFileSync(join(report, 'request.json'), JSON.stringify({ pr: 7, commit }));
  writeFileSync(join(report, 'pairs', 'home-before.png'), 'b');
  writeFileSync(join(report, 'pairs', 'home-after.png'), 'a');
  writeFileSync(join(report, 'review.md'), '**Blocking**\n\n- None.\n');
  if (page) writeFileSync(join(report, 'page.html'), page);
  const gh = join(root, 'gh');
  writeFileSync(gh, `#!/bin/sh\necho "$@" >> "${join(root, 'gh.log')}"\necho '{"body":"Fixes #3.","headRefOid":"${commit}","state":"OPEN"}'\n`);
  chmodSync(gh, 0o755);
  return { root, report, gh };
}

test('--dry-run writes the description from ship.json\'s page name and changes nothing on GitHub', () => {
  const { root, report, gh } = checkout({ page: `<meta name="pr-head" content="${commit}">` });
  try {
    const run = spawnSync(process.execPath, [script, '--report', report, '--dry-run'], { cwd: root, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh } });
    assert.equal(run.status, 0, run.stderr);
    assert.ok(run.stdout.startsWith(`Fixes #3.\n\n${MARKER}`), run.stdout);
    assert.match(run.stdout, /report\/page\.html`/);
    assert.match(run.stdout, /\*\*home\*\*/);
    assert.doesNotMatch(execFileSync('cat', [join(root, 'gh.log')], { encoding: 'utf8' }), /edit|statuses/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a page stamped for another commit, or none at all, keeps the review off the PR and names the build command', () => {
  for (const page of [`<meta name="pr-head" content="${'a'.repeat(40)}">`, null]) {
    const { root, report, gh } = checkout({ page });
    try {
      const run = spawnSync(process.execPath, [script, '--report', report], { cwd: root, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh } });
      assert.equal(run.status, 1);
      assert.match(run.stderr, /no review goes on the PR: .*(shows commit aaaaaaaaa|is missing).*Build it with make review/);
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  }
});
