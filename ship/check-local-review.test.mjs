import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { fromRest, linkedVerdict, verdicts } from './check-local-review.mjs';
import { repoSlug, shipConfig } from './config.mjs';
import { pageBlock } from './review-link.mjs';

const script = fileURLToPath(new URL('./check-local-review.mjs', import.meta.url));
const sha = 'c9680064cd8f84f56f6db1860331d127ce10891a';
const other = '0'.repeat(40);
const find = (pr) => ({ page: null, problem: `no receipt for PR ${pr.number}` });

test('every open PR gets the page check, a draft too (no PR is ever a draft)', () => {
  const prs = fromRest([{ number: 7, node_id: 'N7', draft: false, head: { ref: 'a', sha } }, { number: 3, node_id: 'N3', draft: true, head: { ref: 'b', sha: other } }]);
  const results = verdicts(prs, find);
  assert.deepEqual(results.map((result) => [result.number, result.page, result.problem]), [[7, null, 'no receipt for PR 7'], [3, null, 'no receipt for PR 3']]);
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

test('a ready PR is judged by the published review page its description links for its head, from any harness', () => {
  const block = pageBlock({ link: 'https://pages.example/review-7', commit: sha, merge: 'node scripts/ship/merge.mjs 7', gate: 'passed' });
  const never = () => assert.fail('the fallback is not read when the link is there');
  assert.deepEqual(linkedVerdict({ number: 7, head: sha, body: `${block}\n\nWhat it does.` }, never), { page: 'https://pages.example/review-7', problem: null });
  const stale = linkedVerdict({ number: 7, head: other, body: block }, () => ({ page: '/receipt', problem: null }));
  assert.match(stale.problem, /the linked review page shows c9680064c, not the head 000000000 \(open the page/);
  assert.match(linkedVerdict({ number: 7, head: sha, body: '' }, () => ({ page: null, problem: 'no session' })).problem, /links no published review page; no session/);
  assert.deepEqual(linkedVerdict({ number: 7, head: sha, body: '' }, () => ({ page: '/receipt', problem: null }), false), { page: '/receipt', problem: null });
});

test('end to end: the PR without a linked page fails and names the missing receipt', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-local-review-'));
  try {
    const repo = join(root, 'repo');
    mkdirSync(repo);
    execFileSync('git', ['init', '-q', '-b', 'main'], { cwd: repo });
    execFileSync('git', ['remote', 'add', 'origin', 'https://github.com/acme/widgets.git'], { cwd: repo });
    const pulls = [{ number: 7, node_id: 'N7', draft: false, head: { ref: 'a', sha } }];
    writeFileSync(join(root, 'gh'), `#!/bin/sh\necho '${JSON.stringify(pulls)}'\n`);
    chmodSync(join(root, 'gh'), 0o755);
    const env = { ...process.env, SHIP_GH: join(root, 'gh'), SHIP_LEDGER_DIR: join(root, 'ledger') };
    const run = spawnSync(process.execPath, [script], { cwd: repo, encoding: 'utf8', env });
    assert.equal(run.status, 0, run.stderr); // advisory since 2026-12-03: it only lists
    assert.match(run.stdout, /#7 c9680064c MISSING: the description links no published review page; /);
    assert.match(run.stderr, /link it with bin\/ship publish --record/);
    assert.equal(spawnSync(process.execPath, [script, '--warn'], { cwd: repo, encoding: 'utf8', env }).status, 0);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
