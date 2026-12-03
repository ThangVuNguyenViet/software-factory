import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { findings, problem } from './check-no-raw-markdown.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));
const script = fileURLToPath(new URL('./check-no-raw-markdown.mjs', import.meta.url));

function tree(files) {
  const root = mkdtempSync(join(tmpdir(), 'no-raw-markdown-'));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}

test('nothing in this checkout tells an agent to show the person a raw Markdown file', () => {
  assert.deepEqual(findings(repo), []);
});

test('the real mistake fails: a card that sent the person to a .md', () => {
  // owner, 2026-11-26: a decision card linked a .md and Pane showed it as raw text
  assert.ok(problem('Post the decision card with --links pointing at $PANE_SCRATCH_DIR/remains.md'));
  assert.ok(problem('Open research.md beside the run so the owner can read it'));
  assert.ok(problem('orca tab create --url .orca/scratch/notes.md --yes'));
  assert.ok(problem('Attach report.md to the ticket\'s to-do'));
  assert.ok(problem('Show the person summary.txt when the build stops'));
  assert.ok(problem('ask: "Are these changes good? (.orca/scratch/page.md has its link)"'));
});

test('reading, writing and handing a .md between agents passes, and so does its rendered page', () => {
  assert.ok(!problem('Read $PANE_SCRATCH_DIR/grill.md first when it exists'));
  assert.ok(!problem('Report spec ready with $PANE_SCRATCH_DIR/spec.md as --summary-file'));
  assert.ok(!problem('Open research.html beside the run, rendered from research.md'));
  assert.ok(!problem('Run node review/markdown-page.mjs --in notes.md --out notes.html, then open it beside the run'));
  assert.ok(!problem('Read its SKILL.md and open the page beside the run'));
});

test('the CLI fails on a prompt and a worker brief that link a .md, and names the fix', () => {
  const root = tree({
    '.orca/prompts/p.md': 'Then open notes.md in a panel for the owner.\n',
    'docs/agents/brief.md': 'Post the card with --links to report.md.\n',
    'skills/ok/SKILL.md': 'goal: "Read grill.md, write spec.md"\n',
  });
  try {
    const done = spawnSync(process.execPath, [script, root], { encoding: 'utf8' });
    assert.equal(done.status, 0); // advisory since 2026-12-03 (owner): findings are printed, the exit code is 0
    assert.match(done.stderr, /\.orca\/prompts\/p\.md:1:/);
    assert.match(done.stderr, /docs\/agents\/brief\.md:1:/);
    assert.doesNotMatch(done.stderr, /ok\.profile\.yaml/);
    assert.match(done.stderr, /render it first/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
