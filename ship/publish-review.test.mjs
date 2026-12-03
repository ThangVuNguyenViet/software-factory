import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { afterEach, beforeEach, test } from 'node:test';
import { main, pageNotes } from './publish-review.mjs';
import { linkedPage, linkProblem, pageBlock, withPageBlock } from './review-link.mjs';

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
  writeFileSync(join(root, 'ship.json'), JSON.stringify({ review: { merge: 'node {root}/scripts/ship/merge.mjs {pr} --repo {repo}' } }));
  execFileSync('git', ['init', '-q'], { cwd: root });
  edits = [];
});
afterEach(() => rmSync(root, { recursive: true, force: true }));

const args = (...extra) => ['--pr', '7', '--commit', commit, '--repo', 'acme/widgets', ...extra];

test('inside Claude Code the step prints the one tool call and the record command, and changes nothing yet', () => {
  const out = main(args('--page', page), { env: { ...bare, CLAUDECODE: '1' }, call: fakeGh(), root });
  assert.equal(out.publisher, 'claude-artifact');
  assert.deepEqual(out.call, { tool: 'Artifact', file_path: page, files: {}, capabilities: {} });
  assert.match(out.record, /bin\/ship publish --record --pr 7 --commit c9680064c\S* --link <link> --report \S+\/report --repo acme\/widgets$/);
  assert.equal(out.merge_command, `node ${realpathSync(root)}/scripts/ship/merge.mjs 7 --repo acme/widgets`, 'runs from any folder');
  assert.equal(out.gate, undefined, 'no gate is shown');
  assert.equal(edits.length, 0);
});

test('a page that shows no terminal command for its PR is published with a note, never refused', () => {
  writeFileSync(page, `<html><meta name="ship-review" content="commit=${commit} inputs=ab"><body><pre class="mermaid">flowchart LR\n  A --> B</pre><p>Review</p> ${commit}</body></html>`);
  assert.match(pageNotes(page, commit, '7').join('\n'), /shows no terminal merge command/);
  assert.doesNotThrow(() => main(args('--page', page), { env: bare, call: fakeGh(), root }));
  writeFileSync(page, `<html><body><pre class="mermaid">flowchart LR\n  A --> B</pre><code class="command">node merge.mjs 8 --repo acme/widgets</code> ${commit}</body></html>`);
  assert.match(pageNotes(page, commit, '7').join('\n'), /does not name PR 7/);
});

test('a harness that publishes by itself is recorded at once: Pi links the file, the block goes on top of the PR', () => {
  const out = main(args('--page', page), { env: { ...bare, PI_SESSION_ID: 'p-1' }, call: fakeGh(), root });
  assert.equal(out.publisher, 'pi');
  assert.equal(out.link, `file://${page}`);
  assert.equal(out.recorded, true);
  assert.equal(edits.length, 1);
  assert.match(edits[0], /^<!-- ship-page commit=c9680064c/);
  assert.match(edits[0], /run `node \/\S+\/scripts\/ship\/merge\.mjs 7 --repo acme\/widgets` in a terminal: it merges only this commit/);
  assert.doesNotMatch(edits[0], /Gate/);
  assert.match(edits[0], /What this changes\.$/);
});

test('with no harness to show the page nothing is linked, so the PR stays not ready', () => {
  const out = main(args('--page', page), { env: bare, call: fakeGh(), root });
  assert.equal(out.publisher, 'local');
  assert.equal(out.link, null);
  assert.equal(edits.length, 0);
});

test('--record writes the link the agent got back, replacing an older block and keeping the rest', () => {
  const older = withPageBlock('Body text.', pageBlock({ link: 'https://old', commit: 'a'.repeat(40), merge: 'm' }));
  const out = main(args('--record', '--link', 'https://pages.example/r7', '--report', join(root, 'report')), { env: bare, call: fakeGh(commit, older), root });
  assert.equal(out.recorded, true);
  assert.equal(edits[0].match(/ship-page commit=/g).length, 1);
  assert.deepEqual(linkedPage(edits[0]), { link: 'https://pages.example/r7', commit });
  assert.equal(linkProblem(edits[0], commit), null);
  assert.match(edits[0], /Body text\.$/);
});

test('a page that is all words and no picture is published with a note (owner, 2026-11-15, then 2026-11-20)', () => {
  writeFileSync(page, `<html><body><p>Review of ${commit}, told in words only.</p></body></html>`);
  assert.match(pageNotes(page, commit, '7').join('\n'), /no diagram or picture: lead with a Mermaid diagram of what changed/);
  assert.doesNotThrow(() => main(args('--page', page), { env: bare, call: fakeGh(), root }));
});

test('refuses a short sha, a missing page, a PR that moved on, and a record without a link; a page for another commit is a note', () => {
  writeFileSync(page, '<html>another commit</html>');
  assert.match(pageNotes(page, commit, '7').join('\n'), /does not name c9680064c/);
  assert.throws(() => main(args('--page', join(root, 'none.html')), { env: bare, call: fakeGh(), root }), /is missing/);
  assert.throws(() => main(['--pr', '7', '--commit', 'c968006', '--repo', 'a/b', '--page', page], { env: bare, call: fakeGh(), root }), /full 40-character sha/);
  assert.throws(() => main(args('--record', '--link', 'https://x'), { env: bare, call: fakeGh('b'.repeat(40)), root }), /head is bbbbbbbbb, not c9680064c/);
  assert.throws(() => main(args('--record', '--link', '<link>'), { env: bare, call: fakeGh(), root }), /needs --link URL/);
});

test('the default terminal command names the repository, so it runs from any folder', () => {
  writeFileSync(join(root, 'ship.json'), '{}');
  const out = main(args('--record', '--link', 'https://x'), { env: bare, call: fakeGh(), root });
  const out2 = main(args('--record', '--link', 'https://x'), { env: { ...bare, SOFTWARE_FACTORY: '/sf' }, call: fakeGh(), root });
  // Through the loop's merge event (sf#165), never a bare `gh pr merge`.
  assert.equal(out2.merge_command, `/sf/bin/ship merge 7 --repo acme/widgets --commit ${commit}`);
  assert.match(out.merge_command, /\/bin\/ship merge 7 --repo acme\/widgets --commit /);
  assert.doesNotMatch(out.merge_command, /gh pr merge/);
});

test('a page for a repository with a brief ledger gets a note without the Brief coverage block (sf#206)', async () => {
  const repo = mkdtempSync(join(tmpdir(), 'publish-coverage-'));
  try {
    const file = join(repo, 'page.html');
    const visual = '<pre class="mermaid">graph LR\n  a --> b</pre><img src="x.png" alt="after">';
    writeFileSync(file, `${visual}<p>${commit}</p><code class="command">bin/ship merge 5 --commit ${commit}</code>`);
    assert.deepEqual(pageNotes(file, commit, '5', {}, repo), [], 'no ledger, no block needed');
    mkdirSync(join(repo, 'requirements'));
    assert.match(pageNotes(file, commit, '5', {}, repo).join('\n'), /no Brief coverage block/);
    writeFileSync(file, `${visual}<section data-brief-coverage></section><p>${commit}</p><code class="command">bin/ship merge 5 --commit ${commit}</code>`);
    assert.deepEqual(pageNotes(file, commit, '5', {}, repo), []);
  } finally {
    rmSync(repo, { recursive: true, force: true });
  }
});


