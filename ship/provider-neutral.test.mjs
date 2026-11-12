import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { branchSlug, reportFolder, repoSlug, shipConfig } from './config.mjs';
import { check, findings } from './provider-neutral.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));
const script = fileURLToPath(new URL('./provider-neutral.mjs', import.meta.url));

function project(files) {
  const root = mkdtempSync(join(tmpdir(), 'ship-provider-'));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}

test("this repository's ship procedure names no provider-only tool or link", () => {
  assert.deepEqual(check(repo), []);
});

test('the old publish step, which waited for a hosted link from one provider\'s tool, is refused', () => {
  const root = project({
    'ship.json': JSON.stringify({ review: { procedure: ['steps', 'run.sh', 'after_merge.py'] } }),
    'steps/publish.md': 'Publish the review page with the Artifact tool.\n\nReturn JSON with `page_url`: the page\'s claude.ai link.\n',
    'run.sh': '#   run.sh --page <claude.ai link>\n',
    'after_merge.py': "# Never propose or perform a revert.\nlines.append('Proposed: revert it with `git revert -m 1 abc`')\n"
      + '# Nothing is reverted or proposed for revert. No path in this file reverts anything.\nOpen a revert PR. Nothing else.\n',
    'steps/publish.test.mjs': "// a test may quote the Artifact tool and claude.ai\n",
  });
  try {
    const found = check(root);
    assert.ok(found.some((line) => line.startsWith("steps/publish.md:1: one provider's publishing tool")), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('steps/publish.md:3: a link to one provider')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('steps/publish.md:3: the old publish step')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('run.sh:1:')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('after_merge.py:2: a revert proposal')), found.join('\n'));
    assert.ok(!found.some((line) => line.startsWith('after_merge.py:1:')), 'a line saying a revert never happens is allowed');
    assert.ok(!found.some((line) => line.startsWith('after_merge.py:3:')), 'a negated revert is allowed');
    assert.ok(found.some((line) => line.startsWith('after_merge.py:4: a revert proposal')), 'a negation in a later sentence does not excuse a proposal');
    assert.ok(!found.some((line) => line.includes('publish.test.mjs')), 'test files are not part of the procedure');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a harness named as part of the procedure is refused', () => {
  assert.match(findings(repo, [])[0] ?? 'none', /none/);
  const root = project({ 'ship.json': '{"review":{"procedure":["SKILL.md"]}}', 'SKILL.md': 'Open Claude Code and run the review.\n' });
  try {
    assert.match(check(root)[0], /SKILL\.md:1: one agent harness named/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a project that lists no procedure, or a path that is gone, fails rather than passing on nothing', () => {
  const none = project({ 'ship.json': '{"steps":[]}' });
  const gone = project({ 'ship.json': '{"review":{"procedure":["scripts/ship"]}}' });
  try {
    assert.match(check(none)[0], /lists no review\.procedure/);
    assert.match(check(gone)[0], /names scripts\/ship, which does not exist/);
    const run = spawnSync(process.execPath, [script, none], { encoding: 'utf8' });
    assert.equal(run.status, 1);
    assert.match(run.stderr, /lists no review\.procedure/);
  } finally {
    rmSync(none, { recursive: true, force: true });
    rmSync(gone, { recursive: true, force: true });
  }
});

test('ship.json review settings: defaults, overrides and a misspelt key', () => {
  const root = project({ 'ship.json': '{"review":{"report":"out/review-{branch}","context":"acme/reviewed"}}' });
  const typo = project({ 'ship.json': '{"review":{"reports":"x"}}' });
  try {
    const config = shipConfig(root);
    assert.equal(config.context, 'acme/reviewed');
    assert.equal(config.page, 'review.html');
    assert.equal(reportFolder(config, 'ao/team-104/night-watch', '/w'), '/w/out/review-ao-team-104-night-watch');
    assert.equal(reportFolder(shipConfig(typo.replace(/$/, '-none')), 'x', '/w', '/w/.git/worktrees/x'), '/w/.git/worktrees/x/ship-report-files');
    assert.throws(() => shipConfig(typo), /review\.reports is not a ship setting/);
  } finally {
    rmSync(root, { recursive: true, force: true });
    rmSync(typo, { recursive: true, force: true });
  }
});

test('branch slugs and GitHub remotes', () => {
  assert.equal(branchSlug('ao/x/topic'), 'ao-x-topic');
  assert.equal(repoSlug('git@github.com:Owner/repo.git'), 'Owner/repo');
  assert.equal(repoSlug('https://github.com/Owner/repo'), 'Owner/repo');
  assert.equal(repoSlug('https://gitlab.com/Owner/repo.git'), null);
});
