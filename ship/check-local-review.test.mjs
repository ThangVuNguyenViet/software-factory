import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { fromRest, linkedVerdict, verdicts } from './check-local-review.mjs';
import { repoSlug, shipConfig } from './config.mjs';
import { owners, registeredPage } from './publishers/ao.mjs';
import { harnessName, pageRegistry } from './publishers/index.mjs';
import { factsBlock, receiptPath, stamped, writeReceipt } from './stamp.mjs';
import { pageBlock } from './review-link.mjs';

const script = fileURLToPath(new URL('./check-local-review.mjs', import.meta.url));
const sha = 'c9680064cd8f84f56f6db1860331d127ce10891a';
const other = '0'.repeat(40);
const listing = { data: [
  { id: 'acme-4', projectId: 'acme', prs: [{ number: 7 }] },
  { id: 'acme-5', projectId: 'acme', prs: [{ number: 8 }] },
  { id: 'other-1', projectId: 'other', prs: [{ number: 9 }] },
] };
// acme-4 registered page.html, stamped for `sha`; acme-5 registered nothing.
const files = { 'acme-4': [{ path: 'page.html', kind: 'html' }, { path: 'notes.md', kind: 'markdown' }], 'acme-5': [{ path: 'notes.md', kind: 'markdown' }] };
const ao = (args) => {
  if (args[1] === 'ls') return listing;
  return { session: { artifactFiles: files[args[2]] ?? [] } };
};
const problem = (file, commit, where) => (where?.pr !== 7 && where?.pr !== undefined && where?.pr !== 8 ? 'bad call' : (file === '/a/acme-4/page.html' && commit === sha ? null : `${file} shows commit c9680064c, not ${commit.slice(0, 9)}; build it again`));
const find = (overrides) => registeredPage({ project: 'acme', number: 7, head: sha, ao, problem, dir: '/a', ...overrides });

test('the sessions of the project that own the PR are found by number', () => {
  assert.deepEqual(owners(listing, 'acme', 7), ['acme-4']);
  assert.deepEqual(owners(listing, 'acme', 9), []);
});

test('a page registered by the PR\'s session and stamped for its head counts', () => {
  assert.deepEqual(find(), { page: '/a/acme-4/page.html', problem: null });
});

test('every way of not having a registered page for the head fails closed', () => {
  assert.match(find({ head: other }).problem, /shows commit c9680064c, not 000000000/);
  assert.match(find({ number: 8 }).problem, /session acme-5 registered no review page as an artifact/);
  assert.match(find({ number: 9 }).problem, /no acme session owns PR 9/);
  assert.match(find({ project: null }).problem, /no Orchestrator project is named/);
  assert.match(find({ ao: () => { throw new Error('ao: daemon not running'); } }).problem, /sessions could not be read \(ao: daemon not running\)/);
  const unreadable = (args) => (args[1] === 'ls' ? listing : (() => { throw new Error('timeout'); })());
  assert.match(find({ ao: unreadable }).problem, /session acme-4 could not be read/);
});

test('every open PR gets the page check, a draft too (no PR is ever a draft)', () => {
  const prs = fromRest([{ number: 7, node_id: 'N7', draft: false, head: { ref: 'a', sha } }, { number: 3, node_id: 'N3', draft: true, head: { ref: 'b', sha: other } }]);
  const results = verdicts(prs, (pr) => find({ number: pr.number, head: pr.head }));
  assert.deepEqual(results.map((result) => [result.number, result.page, result.problem]), [[7, '/a/acme-4/page.html', null], [3, null, 'no acme session owns PR 3, so no page is registered for it']]);
});

test('ship.json review settings and GitHub remotes', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-config-'));
  try {
    writeFileSync(join(root, 'ship.json'), '{"review":{"context":"acme/reviewed"}}');
    assert.deepEqual([shipConfig(root).context, shipConfig(root).project], ['acme/reviewed', null]);
    writeFileSync(join(root, 'ship.json'), '{"review":{"contxt":"x"}}');
    assert.throws(() => shipConfig(root), /review\.contxt is not a ship setting/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
  assert.equal(repoSlug('git@github.com:Owner/repo.git'), 'Owner/repo');
  assert.equal(repoSlug('https://gitlab.com/Owner/repo.git'), null);
});

test('end to end: one REST list, the page found among the session\'s registered artifacts, exit 1 for the rest', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-local-review-'));
  try {
    const repo = join(root, 'repo');
    mkdirSync(repo);
    execFileSync('git', ['init', '-q', '-b', 'main'], { cwd: repo });
    execFileSync('git', ['remote', 'add', 'origin', 'https://github.com/acme/widgets.git'], { cwd: repo });
    writeFileSync(join(repo, 'ship.json'), '{"review":{"build":"make review"}}');
    mkdirSync(join(root, 'data', 'artifacts', 'acme-4'), { recursive: true });
    writeFileSync(join(root, 'key'), 'k'.repeat(64));
    const merge = `http://127.0.0.1:8765/merge?repo=acme%2Fwidgets&pr=7&sha=${sha}`;
    const facts = factsBlock({ commit: sha, prUrl: 'https://github.com/acme/widgets/pull/7', merge, gate: { ok: true, commit: sha } });
    const page = join(root, 'data', 'artifacts', 'acme-4', 'page.html');
    writeFileSync(page, stamped('<html><head></head><body><h1>Review</h1></body></html>', facts, sha, 'k'.repeat(64)));
    const pulls = [
      { number: 7, node_id: 'N7', draft: false, head: { ref: 'a', sha } },
      { number: 8, node_id: 'N8', draft: false, head: { ref: 'b', sha: other } },
      { number: 3, node_id: 'N3', draft: true, head: { ref: 'c', sha: other } },
    ];
    const bin = (name, body) => { writeFileSync(join(root, name), `#!/bin/sh\necho "$*" >> "${join(root, `${name}.log`)}"\n${body}`); chmodSync(join(root, name), 0o755); return join(root, name); };
    const gh = bin('gh', `echo '${JSON.stringify(pulls)}'\n`);
    const aoBin = bin('ao', `case "$*" in
  "session ls --json") echo '${JSON.stringify(listing)}' ;;
  *acme-4*) echo '${JSON.stringify({ session: { artifactFiles: files['acme-4'] } })}' ;;
  *) echo '${JSON.stringify({ session: { artifactFiles: files['acme-5'] } })}' ;;
esac
`);
    const env = { ...process.env, SF_HARNESS: 'ao', SHIP_GH: gh, SHIP_AO: aoBin, AO_DATA_DIR: join(root, 'data'), AO_PROJECT_ID: 'acme', SHIP_PAGE_KEY: join(root, 'key') };
    // Registered and stamped but never reported to the session: it fails, naming the missing report.
    const unreported = spawnSync(process.execPath, [script], { cwd: repo, encoding: 'utf8', env });
    assert.match(unreported.stdout, /#7 c9680064c MISSING: .*was not reported to its session/);
    process.env.SHIP_PAGE_KEY = env.SHIP_PAGE_KEY;
    writeReceipt(page, { head: sha, session: 'acme-4', merge });
    delete process.env.SHIP_PAGE_KEY;
    writeFileSync(join(root, 'gh.log'), '');
    writeFileSync(join(root, 'ao.log'), '');
    const run = spawnSync(process.execPath, [script], { cwd: repo, encoding: 'utf8', env });
    assert.equal(run.status, 1, run.stderr);
    // A receipt alone is not enough (owner, 2026-11-13): the PR must link the published page.
    assert.match(run.stdout, /#7 c9680064c MISSING: the description links no published review page \(run bin\/ship publish --pr 7 --commit c9680064c/);
    assert.match(run.stdout, /#8 000000000 MISSING: the description links no published review page; session acme-5 registered no review page as an artifact/);
    assert.match(run.stdout, /#3 000000000 MISSING: /);
    assert.match(run.stderr, /#7 #8 #3\. Build one with make review, stamp it with node ship\/stamp\.mjs .*publish it with bin\/ship publish --pr <n>/);
    assert.match(readFileSync(join(root, 'gh.log'), 'utf8'), /^api -X GET repos\/acme\/widgets\/pulls\?state=open/);
    assert.equal(readFileSync(join(root, 'ao.log'), 'utf8').split('\n').filter((line) => line === 'session ls --json').length, 1, 'the session list is read once');
    assert.equal(spawnSync(process.execPath, [script, '--warn'], { cwd: repo, encoding: 'utf8', env }).status, 0);
    assert.doesNotMatch(readFileSync(join(root, 'gh.log'), 'utf8'), /convertPullRequestToDraft/, 'nothing makes a draft');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a ready PR is judged by the published review page its description links for its head, from any harness', () => {
  const block = pageBlock({ link: 'https://pages.example/review-7', commit: sha, merge: 'node scripts/ship/merge.mjs 7', gate: 'passed' });
  const never = () => assert.fail('the fallback is not read when the link is there');
  assert.deepEqual(linkedVerdict({ number: 7, head: sha, body: `${block}\n\nWhat it does.` }, never), { page: 'https://pages.example/review-7', problem: null });
  const stale = linkedVerdict({ number: 7, head: other, body: block }, () => ({ page: '/receipt', problem: null }));
  assert.match(stale.problem, /the linked review page shows c9680064c, not the head 000000000 \(run bin\/ship publish --pr 7/);
  assert.match(linkedVerdict({ number: 7, head: sha, body: '' }, () => ({ page: null, problem: 'no session' })).problem, /links no published review page; no session/);
  assert.deepEqual(linkedVerdict({ number: 7, head: sha, body: '' }, () => ({ page: '/receipt', problem: null }), false), { page: '/receipt', problem: null });
});

test('the harness in use is read as loop/scripts/harness.py reads it: SF_HARNESS, the machine\'s choice, loop.yaml, else none', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-harness-'));
  try {
    const factory = join(root, 'factory');
    mkdirSync(join(factory, 'loop'), { recursive: true });
    writeFileSync(join(factory, 'loop', 'loop.yaml'), 'autostart:\n  launch: false\nharness:\n  # which one\n  use: claude-project   # today\n  ao:\n    agent:\n');
    const ledger = join(root, 'ledger');
    assert.equal(harnessName({ SHIP_LEDGER_DIR: ledger }, factory), 'claude-project');
    mkdirSync(join(ledger, 'loop'), { recursive: true });
    writeFileSync(join(ledger, 'loop', 'harness'), 'ao\n');
    assert.equal(harnessName({ SHIP_LEDGER_DIR: ledger }, factory), 'ao');
    assert.equal(harnessName({ SHIP_LEDGER_DIR: ledger, SF_HARNESS: 'none' }, factory), 'none');
    assert.equal(harnessName({ SHIP_LEDGER_DIR: join(root, 'absent') }, join(root, 'nowhere')), 'none');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('under a harness that is not AO the page registry fails closed and AO is never asked', () => {
  for (const harness of ['claude-project', 'none']) {
    const registered = pageRegistry({ env: { SHIP_AO: '/nowhere/ao' }, project: 'acme', harness });
    assert.deepEqual(registered({ repo: 'acme/widgets', number: 7, head: sha }), { page: null, problem: `the ${harness} harness keeps no page registry` });
  }
});

test('end to end under claude-project: the PR without a linked page fails, naming the missing registry, and ao is never run', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-local-review-cp-'));
  try {
    const repo = join(root, 'repo');
    mkdirSync(repo);
    execFileSync('git', ['init', '-q', '-b', 'main'], { cwd: repo });
    execFileSync('git', ['remote', 'add', 'origin', 'https://github.com/acme/widgets.git'], { cwd: repo });
    const pulls = [{ number: 7, node_id: 'N7', draft: false, head: { ref: 'a', sha } }];
    const bin = (name, body) => { writeFileSync(join(root, name), `#!/bin/sh\necho "$*" >> "${join(root, `${name}.log`)}"\n${body}`); chmodSync(join(root, name), 0o755); return join(root, name); };
    const env = { ...process.env, SF_HARNESS: 'claude-project', SHIP_GH: bin('gh', `echo '${JSON.stringify(pulls)}'\n`), SHIP_AO: bin('ao', 'exit 1\n'), SHIP_LEDGER_DIR: join(root, 'ledger') };
    const run = spawnSync(process.execPath, [script], { cwd: repo, encoding: 'utf8', env });
    assert.equal(run.status, 1, run.stderr);
    assert.match(run.stdout, /#7 c9680064c MISSING: the description links no published review page; the claude-project harness keeps no page registry/);
    assert.throws(() => readFileSync(join(root, 'ao.log'), 'utf8'), /ENOENT/, 'ao was run under claude-project');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
