import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, test } from 'node:test';
import { gateFor, main } from './publish-review.mjs';
import { gateLine, linkedPage, linkProblem, pageBlock, withPageBlock } from './review-link.mjs';

const commit = 'c9680064cd8f84f56f6db1860331d127ce10891a';
const bare = { HOME: '/nowhere', PATH: process.env.PATH };
let root;
let page;
let edits;

/** A fake gh: a PR at `head` with `body`; PATCH calls are kept in `edits`. */
const fakeGh = (head = commit, body = 'What this changes.') => (args, input) => {
  if (args.includes('PATCH')) { edits.push(JSON.parse(input).body); return '{}'; }
  return JSON.stringify({ head: { sha: head }, body });
};

beforeEach(() => {
  root = mkdtempSync(join(tmpdir(), 'ship-publish-review-'));
  mkdirSync(join(root, 'report'));
  page = join(root, 'report', 'review.html');
  writeFileSync(page, `<html><meta name="ship-review" content="commit=${commit} inputs=ab"><body><pre class="mermaid">flowchart LR\n  A --> B</pre><p>Review</p> <code class="command">node ${root}/scripts/ship/merge.mjs 7 --repo acme/widgets</code> ${commit}</body></html>`);
  writeFileSync(join(root, 'report', 'gate.json'), JSON.stringify({ ok: true, commit }));
  writeFileSync(join(root, 'ship.json'), JSON.stringify({ review: { merge: 'node {root}/scripts/ship/merge.mjs {pr} --repo {repo}' } }));
  execFileSync('git', ['init', '-q'], { cwd: root });
  edits = [];
});
afterEach(() => rmSync(root, { recursive: true, force: true }));

/** What `fn` prints on stderr, and its result: the page checks are advisory since 2026-12-03 (owner), so they are warnings. */
const warned = (fn) => {
  const said = [];
  const log = console.error;
  console.error = (text) => said.push(text);
  try {
    return { result: fn(), said: said.join('\n') };
  } finally {
    console.error = log;
  }
};

const args = (...extra) => ['--pr', '7', '--commit', commit, '--repo', 'acme/widgets', ...extra];

test('a page is linked by its file URL and the step changes only the PR description', () => {
  const out = main(args('--page', page), { env: bare, call: fakeGh(), root });
  assert.equal(out.link, `file://${page}`);
  assert.equal(out.merge_command, `node ${realpathSync(root)}/scripts/ship/merge.mjs 7 --repo acme/widgets`, 'runs from any folder');
  assert.equal(out.gate, 'passed on `c9680064c`');
  assert.equal(out.recorded, true);
  assert.equal(edits.length, 1);
});

test('a page that shows no terminal command for its PR is warned about, and still linked', () => {
  writeFileSync(page, `<html><meta name="ship-review" content="commit=${commit} inputs=ab"><body><pre class="mermaid">flowchart LR\n  A --> B</pre><p>Review</p> ${commit}</body></html>`);
  let run = warned(() => main(args('--page', page), { env: bare, call: fakeGh(), root }));
  assert.equal(run.result.recorded, true);
  assert.match(run.said, /shows no terminal merge command/);
  writeFileSync(page, `<html><body><pre class="mermaid">flowchart LR\n  A --> B</pre><code class="command">node merge.mjs 8 --repo acme/widgets</code> ${commit}</body></html>`);
  run = warned(() => main(args('--page', page), { env: bare, call: fakeGh(), root }));
  assert.match(run.said, /does not name PR 7/);
});

test('warns about a page that is all words and no picture (owner, 2026-11-15), and links it anyway', () => {
  writeFileSync(page, `<html><body><p>Review of ${commit}, told in words only.</p></body></html>`);
  const run = warned(() => main(args('--page', page), { env: bare, call: fakeGh(), root }));
  assert.equal(run.result.recorded, true);
  assert.match(run.said, /warning \(advisory, linked anyway\).*no diagram or picture: lead with an archify graph of what changed/s);
});

test('warns about a page for another commit and a PR that moved on; a short sha, a record without a link and a missing page still stop', () => {
  writeFileSync(page, '<html>another commit</html>');
  assert.match(warned(() => main(args('--page', page), { env: bare, call: fakeGh(), root })).said, /does not name c9680064c/);
  assert.throws(() => main(['--pr', '7', '--commit', 'c968006', '--repo', 'a/b', '--page', page], { env: bare, call: fakeGh(), root }), /needs the full commit/);
  const moved = warned(() => main(args('--record', '--link', 'https://x'), { env: bare, call: fakeGh('b'.repeat(40)), root }));
  assert.equal(moved.result.recorded, true);
  assert.match(moved.said, /head is bbbbbbbbb, not c9680064c/);
  assert.throws(() => main(args('--record', '--link', '<link>'), { env: bare, call: fakeGh(), root }), /needs --link URL/);
  assert.throws(() => main(args('--page', join(root, 'nothing.html')), { env: bare, call: fakeGh(), root }), /is missing/);
});

test('a gate that ran on another commit, or none, is said plainly', () => {
  writeFileSync(join(root, 'report', 'gate.json'), JSON.stringify({ ok: true, commit: 'd'.repeat(40) }));
  assert.match(main(args('--record', '--link', 'https://x', '--report', join(root, 'report')), { env: bare, call: fakeGh(), root }).gate, /ran on `ddddddddd`, not on this commit/);
  assert.equal(main(args('--record', '--link', 'https://x', '--report', join(root, 'nothing')), { env: bare, call: fakeGh(), root }).gate, 'not run for this commit');
  writeFileSync(join(root, 'report', 'gate.json'), JSON.stringify({ commit, unrunnable: 'no Mac here' }));
  assert.equal(main(args('--record', '--link', 'https://x', '--report', join(root, 'report')), { env: bare, call: fakeGh(), root }).gate, 'could not run here (no Mac here)');
});

test('the default terminal command names the repository, so it runs from any folder', () => {
  writeFileSync(join(root, 'ship.json'), '{}');
  const out = main(args('--record', '--link', 'https://x'), { env: bare, call: fakeGh(), root });
  const out2 = main(args('--record', '--link', 'https://x'), { env: { ...bare, SOFTWARE_FACTORY: '/sf' }, call: fakeGh(), root });
  // Through the SDLC merge gate and the loop's merge event (sf#165), never a bare `gh pr merge`.
  assert.equal(out2.merge_command, `/sf/bin/ship merge 7 --repo acme/widgets --commit ${commit}`);
  assert.match(out.merge_command, /\/bin\/ship merge 7 --repo acme\/widgets --commit /);
  assert.doesNotMatch(out.merge_command, /gh pr merge/);
});

test('a page for a repository with a brief ledger needs the Brief coverage block (sf#206)', async () => {
  const { pageProblem } = await import('./publish-review.mjs');
  const repo = mkdtempSync(join(tmpdir(), 'publish-coverage-'));
  try {
    const file = join(repo, 'page.html');
    const visual = '<pre class="mermaid">graph LR\n  a --> b</pre><img src="x.png" alt="after">';
    writeFileSync(file, `${visual}<p>${commit}</p><code class="command">bin/ship merge 5 --commit ${commit}</code>`);
    assert.equal(pageProblem(file, commit, '5', {}, repo), null, 'no ledger, no block needed');
    mkdirSync(join(repo, 'requirements'));
    assert.match(pageProblem(file, commit, '5', {}, repo), /no Brief coverage block/);
    writeFileSync(file, `${visual}<section data-brief-coverage></section><p>${commit}</p><code class="command">bin/ship merge 5 --commit ${commit}</code>`);
    assert.equal(pageProblem(file, commit, '5', {}, repo), null);
  } finally {
    rmSync(repo, { recursive: true, force: true });
  }
});


test('the gate line reads the train gate: a waiting head and a train pass (sf#239)', () => {
  const train = { commit: 'd0fe6e4bea5e173349a1822f2b09f2cb8ac39ac2', main: 'b'.repeat(40), base: 'main', prs: [220, 240] };
  assert.equal(gateLine({ ok: false, trainWaiting: true, commit, steps: [] }, commit), 'waits for the train gate (`ship train`)');
  assert.equal(gateLine({ ok: true, commit, train, steps: [] }, commit), 'passed in train `d0fe6e4be` (#220 #240 merged onto main)');
});

test('the gate line says when a step ran only the changed files and screens, so a scoped pass never reads as a full one', () => {
  const step = (scope) => ({ step: 'tests', exitCode: 0, scope: [scope] });
  const scoped = { ok: true, commit, scoped: true, steps: [step({ summary: 'ran 3 of 36 test files, 1 of 8 screens, 6 s vs 10 s full', full: false })] };
  assert.equal(gateLine(scoped, commit), `passed on \`${commit.slice(0, 9)}\` (scoped: ran 3 of 36 test files, 1 of 8 screens, 6 s vs 10 s full; the merge-time gate runs everything)`);
  const full = { ok: true, commit, steps: [step({ summary: 'ran all 36 test files (full run: package.json changed)', full: true })] };
  assert.equal(gateLine(full, commit), `passed on \`${commit.slice(0, 9)}\` (ran all 36 test files (full run: package.json changed))`);
  assert.equal(gateLine({ ok: true, commit, steps: [{ step: 'lint', exitCode: 0 }] }, commit), `passed on \`${commit.slice(0, 9)}\``);
});

test('with no gate.json for the commit, the gate comes from the Mac record, where a train pass lands (sf#239)', () => {
  const folder = mkdtempSync(join(tmpdir(), 'gate-for-'));
  try {
    const train = { commit: 'd'.repeat(40), main: 'b'.repeat(40), base: 'main', prs: [220] };
    const recorded = (repo, sha) => (repo === 'o/r' && sha === commit ? { state: 'success', gate: { ok: true, commit: 'x', train, steps: [] } } : null);
    assert.deepEqual(gateFor(folder, 'o/r', commit, recorded), { ok: true, commit, train, steps: [] });
    writeFileSync(join(folder, 'gate.json'), JSON.stringify({ ok: false, trainWaiting: true, commit, steps: [] }));
    assert.equal(gateFor(folder, 'o/r', commit, recorded).train.commit, train.commit, 'a waiting gate.json gives way to the recorded pass');
    writeFileSync(join(folder, 'gate.json'), JSON.stringify({ ok: true, commit, steps: [] }));
    assert.equal(gateFor(folder, 'o/r', commit, recorded).train, undefined, 'a gate that ran on this commit stays');
    assert.equal(gateFor(mkdtempSync(join(tmpdir(), 'gate-for-')), 'o/r', 'e'.repeat(40), recorded), null);
  } finally {
    rmSync(folder, { recursive: true, force: true });
  }
});

