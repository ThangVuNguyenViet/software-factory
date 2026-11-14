import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { BODY_LIMIT, MARKER, findings, mermaidProblem, reviewSection, reviewedStatus, screenPairs, statusDescription, withReview } from './publish.mjs';
import { factsBlock, stamped } from './stamp.mjs';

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

const KEY = 'k'.repeat(64);
const MERGE = (sha) => `http://127.0.0.1:1/merge?repo=acme%2Fwidgets&pr=7&sha=${sha}`;
const signed = (sha) => stamped('<html><head></head><body><h1>Review</h1></body></html>',
  factsBlock({ commit: sha, prUrl: 'https://github.com/acme/widgets/pull/7', merge: MERGE(sha), gate: { ok: true, commit: sha } }), sha, KEY);

function checkout({ page, pairs = true }) {
  const root = mkdtempSync(join(tmpdir(), 'ship-publish-repo-'));
  const run = (...args) => execFileSync('git', args, { cwd: root, encoding: 'utf8' }).trim();
  run('init', '-q', '-b', 'main');
  run('remote', 'add', 'origin', 'git@github.com:acme/widgets.git');
  writeFileSync(join(root, 'ship.json'), JSON.stringify({ review: { build: 'make review' } }));
  const keyDir = mkdtempSync(join(tmpdir(), 'ship-publish-key-'));
  writeFileSync(join(keyDir, 'key'), KEY);
  const report = join(root, 'report');
  mkdirSync(join(report, 'pairs'), { recursive: true });
  writeFileSync(join(report, 'request.json'), JSON.stringify({ pr: 7, commit }));
  if (pairs) {
    writeFileSync(join(report, 'pairs', 'home-before.png'), 'b');
    writeFileSync(join(report, 'pairs', 'home-after.png'), 'a');
  }
  writeFileSync(join(report, 'review.md'), '**Blocking**\n\n- None.\n');
  if (page) writeFileSync(join(root, 'page.html'), page);
  const gh = join(root, 'gh');
  writeFileSync(gh, `#!/bin/sh\necho "$@" >> "${join(root, 'gh.log')}"\necho '{"body":"Fixes #3.","head":{"sha":"${commit}"},"state":"open","merged_at":null}'\n`);
  chmodSync(gh, 0o755);
  const ao = join(root, 'ao');
  writeFileSync(ao, `#!/bin/sh\nprintf '%s\\n' "$*" >> "${join(root, 'ao.log')}"\n`);
  chmodSync(ao, 0o755);
  const { CLAUDECODE, PI_SESSION_ID, SHIP_PUBLISHER, ...outside } = process.env;
  const env = { ...outside, SHIP_GH: gh, SHIP_AO: ao, SHIP_PAGE_KEY: join(keyDir, 'key'), AO_SESSION_ID: 'acme-4', AO_ARTIFACT_DIR: root };
  const publish = (...extra) => spawnSync(process.execPath, [script, '--report', report, '--page', join(root, 'page.html'), ...extra], { cwd: root, encoding: 'utf8', env });
  return { root, report, publish, env };
}

test('--dry-run writes the description for a stamped page and changes nothing on GitHub', () => {
  const { root, publish } = checkout({ page: signed(commit) });
  try {
    const run = publish('--dry-run');
    assert.equal(run.status, 0, run.stderr);
    assert.ok(run.stdout.startsWith(`Fixes #3.\n\n${MARKER}`), run.stdout);
    assert.match(run.stdout, /page\.html`/);
    assert.match(run.stdout, /\*\*home\*\*/);
    assert.doesNotMatch(readFileSync(join(root, 'gh.log'), 'utf8'), /edit|statuses/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('the review status goes on the PR only from a page stamped for its head; a hand-written page posts nothing', () => {
  const hand = `<html><body><p>Commit ${commit}</p><p>https://github.com/acme/widgets/pull/7</p></body></html>`;
  for (const [page, said] of [[signed('a'.repeat(40)), /shows commit aaaaaaaaa/], [hand, /lacks the Merge link for d5e9beb06/], [null, /is missing/]]) {
    const { root, publish } = checkout({ page });
    try {
      const run = publish();
      assert.equal(run.status, 1);
      assert.match(run.stderr, said);
      assert.match(run.stderr, /Build it with make review, then node ship\/stamp\.mjs/);
      assert.ok(!existsSync(join(root, 'gh.log')) || !/statuses/.test(readFileSync(join(root, 'gh.log'), 'utf8')));
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  }
});

test('a worker that publishes gets exactly one checkpoint with the page and the Merge link for that head, and a receipt', async () => {
  const { root, publish, env } = checkout({ page: signed(commit), pairs: false });
  try {
    const run = publish();
    assert.equal(run.status, 0, run.stderr);
    assert.equal(JSON.parse(run.stdout).reported, 'reported');
    const page = join(root, 'page.html');
    const calls = readFileSync(join(root, 'ao.log'), 'utf8').trim().split('\n');
    assert.deepEqual(calls.map((line) => line.split(' ').slice(0, 2).join(' ')), ['artifact add', 'report --checkpoint']);
    assert.equal(calls[0], `artifact add ${page}`);
    assert.ok(calls[1].includes(`--artifact ${page}`), calls[1]);
    assert.ok(calls[1].includes('--pr-created https://github.com/acme/widgets/pull/7'), calls[1]);
    assert.ok(calls[1].includes(`Merge this commit: ${MERGE(commit)}`), calls[1]);
    assert.equal(calls.filter((line) => line.startsWith('report')).length, 1);
    const { reportProblem } = await import('./stamp.mjs');
    process.env.SHIP_PAGE_KEY = env.SHIP_PAGE_KEY;
    try {
      assert.equal(reportProblem(page, commit), null);
      writeFileSync(page, readFileSync(page, 'utf8').replace('Review', 'Review, edited'));
      assert.match(reportProblem(page, commit), /changed after it was reported/);
    } finally {
      delete process.env.SHIP_PAGE_KEY;
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('outside a worker session nothing is reported, and the page then fails the local check', () => {
  const { root, report, env: worker } = checkout({ page: signed(commit), pairs: false });
  try {
    const env = { ...worker };
    delete env.AO_SESSION_ID;
    const run = spawnSync(process.execPath, [script, '--report', report, '--page', join(root, 'page.html')], { cwd: root, encoding: 'utf8', env });
    assert.equal(run.status, 0, run.stderr);
    assert.match(JSON.parse(run.stdout).reported, /not reported: no AO_SESSION_ID/);
    assert.ok(!existsSync(join(root, 'ao.log')));
    assert.ok(!existsSync(join(root, 'page.html.reported.json')), 'no receipt, so check-local-review fails the PR');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('publish reads and edits the PR through REST only, never GraphQL', () => {
  const { root, publish } = checkout({ page: signed(commit), pairs: false });
  try {
    assert.equal(publish().status, 0);
    const calls = readFileSync(join(root, 'gh.log'), 'utf8').trim().split('\n');
    assert.ok(calls.every((line) => line.startsWith('api -X ')), calls.join('\n'));
    assert.ok(!calls.some((line) => /graphql|^pr /.test(line)), calls.join('\n'));
    assert.deepEqual(calls.map((line) => line.split(' ').slice(0, 4).join(' ')), [
      'api -X GET repos/acme/widgets/pulls/7', 'api -X PATCH repos/acme/widgets/pulls/7', `api -X POST repos/acme/widgets/statuses/${commit}`,
    ]);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
