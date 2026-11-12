import assert from 'node:assert/strict';
import { execFileSync, spawnSync } from 'node:child_process';
import { chmodSync, mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { fromRest, verdicts, worktreesByBranch } from './check-local-review.mjs';

const script = fileURLToPath(new URL('./check-local-review.mjs', import.meta.url));
const sha = 'c9680064cd8f84f56f6db1860331d127ce10891a';
const other = '0'.repeat(40);
const pr = (overrides = {}) => ({ number: 7, branch: 'ao/x/topic', head: sha, draft: false, ...overrides });
// The page in /w was stamped for `sha`; nothing exists anywhere else.
const problem = (file, commit) => (file.startsWith('/w/') ? (commit === sha ? null : `${file} shows commit c9680064c, not ${commit.slice(0, 9)}; build it again`) : `${file} is missing`);

test('worktrees are found by the branch they have checked out', () => {
  const porcelain = 'worktree /main\nHEAD a\nbranch refs/heads/main\n\nworktree /w\nHEAD b\nbranch refs/heads/ao/x/topic\n\nworktree /d\nHEAD c\ndetached\n';
  assert.deepEqual(worktreesByBranch(porcelain), { main: ['/main'], 'ao/x/topic': ['/w'] });
});

test('GitHub\'s REST list of pulls gives the branch, head and draft flag', () => {
  assert.deepEqual(fromRest([{ number: 3, draft: true, head: { ref: 'b', sha } }]), [{ number: 3, branch: 'b', head: sha, draft: true }]);
});

test('a ready PR whose local page is stamped for its head passes and names the page', () => {
  const [result] = verdicts([pr()], () => ['/w/page.html', '/main/page.html'], problem);
  assert.deepEqual([result.problem, result.page], [null, '/w/page.html']);
});

test('a ready PR with no local page at all is listed', () => {
  assert.equal(verdicts([pr()], () => ['/main/page.html'], problem)[0].problem, `no local review page for ${sha}`);
});

test('a ready PR that moved after its page was built is listed with the reason', () => {
  assert.match(verdicts([pr({ head: other })], () => ['/w/page.html'], problem)[0].problem, /shows commit c9680064c, not 000000000/);
});

test('a draft PR is exempt', () => {
  const [result] = verdicts([pr({ draft: true })], () => [], problem);
  assert.deepEqual([result.draft, result.problem], [true, null]);
});

test('end to end: the page is found in the PR\'s worktree, under the git directory ship.json names', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-local-review-'));
  const git = (cwd, ...args) => execFileSync('git', args, { cwd, encoding: 'utf8' }).trim();
  try {
    const main = join(root, 'main');
    mkdirSync(main);
    git(main, 'init', '-q', '-b', 'main');
    git(main, 'remote', 'add', 'origin', 'https://github.com/acme/widgets.git');
    writeFileSync(join(main, 'ship.json'), '{"review":{"build":"make review"}}');
    git(main, 'add', '.');
    git(main, '-c', 'user.email=a@b', '-c', 'user.name=a', 'commit', '-qm', 'one');
    git(main, 'worktree', 'add', '-q', '-b', 'ao/x/ready', join(root, 'ready'));
    const head = git(join(root, 'ready'), 'rev-parse', 'HEAD');
    const report = join(git(join(root, 'ready'), 'rev-parse', '--absolute-git-dir'), 'ship-report-files');
    mkdirSync(report, { recursive: true });
    writeFileSync(join(report, 'review.html'), `<meta name="pr-head" content="${head}">`);
    const pulls = [
      { number: 1, draft: false, head: { ref: 'ao/x/ready', sha: head } },
      { number: 2, draft: false, head: { ref: 'ao/x/lost', sha: other } },
      { number: 3, draft: true, head: { ref: 'ao/x/wip', sha: other } },
    ];
    const gh = join(root, 'gh');
    writeFileSync(gh, `#!/bin/sh\necho "$@" > "${join(root, 'gh.args')}"\necho '${JSON.stringify(pulls)}'\n`);
    chmodSync(gh, 0o755);
    const run = spawnSync(process.execPath, [script], { cwd: main, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh } });
    assert.equal(run.status, 1, run.stderr);
    assert.match(run.stdout, new RegExp(`#1 ${head.slice(0, 9)} ok: .*ship-report-files/review\\.html`));
    assert.match(run.stdout, /#2 000000000 MISSING: no local review page/);
    assert.match(run.stdout, /#3 000000000 draft, exempt/);
    assert.match(run.stderr, /1 ready PR\(s\) .*#2\. Build one with make review/);
    assert.match(execFileSync('cat', [join(root, 'gh.args')], { encoding: 'utf8' }), /api -X GET repos\/acme\/widgets\/pulls\?state=open/);
    const warned = spawnSync(process.execPath, [script, '--warn'], { cwd: main, encoding: 'utf8', env: { ...process.env, SHIP_GH: gh } });
    assert.equal(warned.status, 0);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
