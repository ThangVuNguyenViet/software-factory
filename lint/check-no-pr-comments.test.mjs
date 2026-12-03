import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { findings } from './check-no-pr-comments.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));
const script = fileURLToPath(new URL('./check-no-pr-comments.mjs', import.meta.url));

function tree(files) {
  const root = mkdtempSync(join(tmpdir(), 'no-pr-comments-'));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}

test('no script in this checkout posts a PR or issue comment', () => {
  assert.deepEqual(findings(repo), []);
});

test('every way a script posted a comment fails: one line, split argv, a POST a line away, fields with no -X, the API helpers', () => {
  const root = tree({
    'ship/notify.mjs': "ghCall(['api', '-X', 'POST', `repos/${repo}/issues/${n}/comments`, '-f', `body=${text}`]);\n",
    'ship/hack.mjs': "gh('pr', 'comment', pr, '--repo', repo, '--body', text);\n",
    'bin/note': "#!/bin/sh\ngh issue comment 5 --body-file note.md\n",
    'libexec/ship-notify': "#!/usr/bin/env python3\nstatus, _ = gh(\n    'POST',\n    f'repos/{repo}/issues/{pr}/comments',\n    'body=x',\n)\n",
    'loop/scripts/fields.py': "run('gh', 'api', f'repos/{repo}/pulls/{pr}/reviews', '-f', 'event=COMMENT')\n",
    'pi/tool.ts': 'await octokit.rest.issues.createComment({ owner, repo, issue_number, body });\n',
  });
  try {
    const found = findings(root).map((line) => line.split(': ')[0]);
    assert.deepEqual(found.sort(), [
      'bin/note:2', 'libexec/ship-notify:4', 'loop/scripts/fields.py:1', 'pi/tool.ts:1', 'ship/hack.mjs:1', 'ship/notify.mjs:1',
    ]);
    const run = spawnSync(process.execPath, [script, root], { encoding: 'utf8' });
    assert.equal(run.status, 0); // advisory since 2026-12-03 (owner): findings are printed, the exit code is 0
    assert.match(run.stderr, /no PR or issue comments from scripts \(owner, 2026-11-17\)/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('reading comments, statuses, the PR body, tests, fixtures and docs pass', () => {
  const root = tree({
    'bin/sdlc-check': "#!/usr/bin/env python3\ncomments = gh.maybe(f'repos/{repo}/issues/{n}/comments?per_page=100')\n",
    'ship/ready.mjs': "getJson(`repos/${repo}/issues/${n}/comments?per_page=100`);\nghCall(['api', '-X', 'POST', `repos/${repo}/statuses/${sha}`, '-f', 'state=success']);\n",
    'ship/body.mjs': "ghCall(['api', '-X', 'PATCH', `repos/${repo}/pulls/${n}`, '-f', `body=${body}`]);\n",
    'ship/ready.test.mjs': "gh('pr', 'comment', '1');\n",
    'tests/fixtures/x.py': "gh pr comment 1\n",
    'skills/propose/references/issue-tracker.md': '- **Comment**: `gh issue comment <n> --body-file <file>`.\n',
    'bin/notes.txt': 'gh pr comment 1\n',
  });
  try {
    assert.deepEqual(findings(root), []);
    assert.equal(spawnSync(process.execPath, [script, root], { encoding: 'utf8' }).status, 0);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a file git ignores is not read; an untracked one it does not ignore is', () => {
  const root = tree({
    '.gitignore': 'build/\n',
    'ship/build/post.mjs': "gh('pr', 'comment', pr, '--body', text);\n",
    'ship/post.mjs': "gh('pr', 'comment', pr, '--body', text);\n",
  });
  try {
    assert.equal(spawnSync('git', ['init', '-q', root]).status, 0);
    const found = findings(root);
    assert.ok(!found.some((line) => line.startsWith('ship/build/')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('ship/post.mjs:1:')), found.join('\n'));
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
