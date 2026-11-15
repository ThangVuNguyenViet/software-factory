import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { createServer } from 'node:http';
import { factsBlock, mergeLinks, pageCommits, pageProblem, serverAnswers } from './stamp.mjs';

const script = fileURLToPath(new URL('./stamp.mjs', import.meta.url));
const head = 'c9680064cd8f84f56f6db1860331d127ce10891a';
const old = 'a'.repeat(40);
const repo = 'acme/widgets';
const merge = (sha) => `http://127.0.0.1:1/merge?repo=acme%2Fwidgets&pr=7&sha=${sha}&checkout=%2Fw`;

function workspace({ gate = { ok: true, commit: head, steps: [{ step: 'tests', exitCode: 0 }] }, link = merge(head) } = {}) {
  const root = mkdtempSync(join(tmpdir(), 'ship-stamp-'));
  const report = join(root, 'report');
  mkdirSync(report);
  writeFileSync(join(report, 'request.json'), JSON.stringify({ commit: head, pr: '7' }));
  writeFileSync(join(report, 'gate.json'), JSON.stringify(gate));
  writeFileSync(join(report, 'approval.md'), `# Change\n\nCommit \`${head.slice(0, 9)}\`\n${link ? `\n## Merge\n\nCommit \`${head}\`. [Merge this commit](${link}): it opens a confirm page on this Mac.\n` : ''}`);
  const page = join(root, 'page.html');
  writeFileSync(page, '<!doctype html><html><head><title>Review</title></head><body><h1>What changes</h1></body></html>\n');
  const env = { ...process.env, SHIP_PAGE_KEY: join(root, 'key') };
  const stamp = () => spawnSync(process.execPath, [script, '--report', report, '--page', page], { encoding: 'utf8', env });
  const check = (sha = head) => {
    const saved = process.env.SHIP_PAGE_KEY;
    process.env.SHIP_PAGE_KEY = env.SHIP_PAGE_KEY;
    try {
      return pageProblem(page, sha, { repo, pr: 7 });
    } finally {
      if (saved === undefined) delete process.env.SHIP_PAGE_KEY;
      else process.env.SHIP_PAGE_KEY = saved;
    }
  };
  return { root, report, page, stamp, check, done: () => rmSync(root, { recursive: true, force: true }) };
}

test('a stamped page carries the head sha, the PR link, the Merge link for that sha and the gate, and passes', () => {
  const w = workspace();
  try {
    const run = w.stamp();
    assert.equal(run.status, 0, run.stderr);
    const text = readFileSync(w.page, 'utf8');
    assert.ok(text.includes(head));
    assert.ok(text.includes('https://github.com/acme/widgets/pull/7'));
    assert.deepEqual(mergeLinks(text)[0], { repo, pr: '7', sha: head });
    assert.match(text, /data-gate="passed" data-gate-commit="c9680064c/);
    assert.equal(w.check(), null);
    assert.equal(w.stamp().status, 0, 'stamping again replaces the block and signature');
    assert.equal(readFileSync(w.page, 'utf8').match(/data-ship-facts/g).length, 1);
    assert.equal(w.check(), null);
  } finally {
    w.done();
  }
});

test('a hand-written page with no Merge link fails and the failure names the Merge link', () => {
  const w = workspace();
  try {
    writeFileSync(w.page, `<html><head><meta name="pr-head" content="${head}"></head><body><p>Commit ${head}. https://github.com/acme/widgets/pull/7</p><p>Gate passed.</p></body></html>`);
    assert.match(w.check(), /lacks the Merge link for c9680064c/);
  } finally {
    w.done();
  }
});

test('a hand-written page that copies every element still fails, because only stamp.mjs signs it on this machine', () => {
  const w = workspace();
  try {
    assert.equal(w.stamp().status, 0);
    const forged = readFileSync(w.page, 'utf8').replace(/sig=[0-9a-f]{64}/, `sig=${'0'.repeat(64)}`);
    writeFileSync(w.page, forged);
    assert.match(w.check(), /not stamped by ship\/stamp\.mjs on this machine/);
  } finally {
    w.done();
  }
});

test('a page edited after it was stamped fails', () => {
  const w = workspace();
  try {
    assert.equal(w.stamp().status, 0);
    writeFileSync(w.page, readFileSync(w.page, 'utf8').replace('What changes', 'What changes, edited by hand'));
    assert.match(w.check(), /changed after it was stamped/);
  } finally {
    w.done();
  }
});

test('each missing element is named: the head, the PR link, a Merge link for another sha, the gate', () => {
  const w = workspace();
  try {
    assert.equal(w.stamp().status, 0);
    const text = readFileSync(w.page, 'utf8');
    assert.match(w.check(old), /shows commit c9680064c, not aaaaaaaaa/);
    writeFileSync(w.page, text.replaceAll('https://github.com/acme/widgets/pull/7', 'https://github.com/acme/widgets/pull/8'));
    assert.match(w.check(), /lacks the PR link https:\/\/github\.com\/acme\/widgets\/pull\/7/);
    writeFileSync(w.page, text.replaceAll(`sha=${head}`, `sha=${old}`));
    assert.match(w.check(), /lacks the Merge link for c9680064c \(its Merge link is for aaaaaaaaa\)/);
    writeFileSync(w.page, text.replace(/data-gate="passed"/, ''));
    assert.match(w.check(), /lacks the gate state/);
    writeFileSync(w.page, text.replace('data-gate="passed"', 'data-gate="failed"'));
    assert.match(w.check(), /shows the gate failed on c9680064c, not passed/);
  } finally {
    w.done();
  }
});

test('stamping is refused without a passed gate on the head or without the Merge link request-approval writes', () => {
  for (const [options, said] of [
    [{ gate: { ok: false, commit: head } }, /the gate has not passed on c9680064c/],
    [{ gate: { ok: true, commit: old } }, /the gate has not passed on c9680064c/],
    [{ gate: { ok: true, commit: head, staticOnly: true } }, /the gate has not passed/],
    [{ link: null }, /approval\.md has no Merge link for c9680064c; bin\/ship request-approval --pr 7 writes it/],
    [{ link: merge(old) }, /approval\.md has no Merge link for c9680064c/],
  ]) {
    const w = workspace(options);
    try {
      const run = w.stamp();
      assert.equal(run.status, 1);
      assert.match(run.stderr, said);
      assert.doesNotMatch(readFileSync(w.page, 'utf8'), /data-ship-facts/);
    } finally {
      w.done();
    }
  }
});

test('the commits a page names are read from every stamp bin/ship pr-ready reads', () => {
  assert.deepEqual(pageCommits(`<meta name="pr-head" content="${head}">\nCommit \`${old.slice(0, 9)}\``), [head, old.slice(0, 9)]);
});

test('a Merge button server that does not answer gets a loud line on the page; one that answers gets none', async () => {
  const w = workspace();
  try {
    const run = w.stamp();
    assert.equal(run.status, 0, run.stderr);
    assert.match(run.stderr, /Merge button server is not answering at 127\.0\.0\.1:1; the page says so/);
    assert.match(readFileSync(w.page, 'utf8'), /data-merge-server="down"><strong>The Merge button server is not answering at 127\.0\.0\.1:1\. Start it/);
    assert.equal(w.check(), null, 'the page still stands for the head; the line only warns');
  } finally {
    w.done();
  }
  const server = createServer((request, response) => response.end('ok')).listen(0, '127.0.0.1');
  await new Promise((resolve) => server.once('listening', resolve));
  try {
    const link = `http://127.0.0.1:${server.address().port}/merge?repo=a%2Fb&pr=1&sha=${head}`;
    assert.equal(await serverAnswers(link), true);
    assert.equal(await serverAnswers('http://127.0.0.1:1/merge'), false);
    assert.doesNotMatch(factsBlock({ commit: head, prUrl: 'https://github.com/a/b/pull/1', merge: link, gate: { ok: true }, serverUp: true }), /data-merge-server/);
  } finally {
    server.close();
  }
});

test('without this machine\'s page key every page fails with a message, and a key inside a git checkout is refused', () => {
  const w = workspace();
  try {
    assert.equal(w.stamp().status, 0);
    rmSync(join(w.root, 'key'));
    assert.match(w.check(), /no page key at .*key, so no page can be verified/);
    const repo = join(w.root, 'repo');
    mkdirSync(repo);
    spawnSync('git', ['init', '-q', repo]);
    const run = spawnSync(process.execPath, [script, '--report', w.report, '--page', w.page], { encoding: 'utf8', env: { ...process.env, SHIP_PAGE_KEY: join(repo, 'ship-page.key') } });
    assert.equal(run.status, 1);
    assert.match(run.stderr, /inside the git checkout .*keep it outside every repository/);
  } finally {
    w.done();
  }
});
