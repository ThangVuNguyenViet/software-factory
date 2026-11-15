import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { coreFindings, findings } from './check-ship-provider-neutral.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));
const script = fileURLToPath(new URL('./check-ship-provider-neutral.mjs', import.meta.url));

function tree(files) {
  const root = mkdtempSync(join(tmpdir(), 'ship-provider-'));
  for (const [path, text] of Object.entries(files)) {
    mkdirSync(dirname(join(root, path)), { recursive: true });
    writeFileSync(join(root, path), text);
  }
  return root;
}

test('this checkout names no provider outside ship/publishers/', () => {
  assert.deepEqual(findings(repo), []);
});

test('provider names pass under ship/publishers/ and fail anywhere else in ship/', () => {
  const provider = "// Claude Code's Artifact tool publishes the page; its links live on claude.ai.\n";
  const root = tree({
    'ship/publishers/claude-artifact.mjs': provider,
    'ship/publishers/index.mjs': "import * as codex from './codex.mjs'; // Codex\n",
    'ship/publish.mjs': provider,
    'ship/stamp.mjs': 'if (env.CLAUDECODE) {}\n',
    'ship/nested/tool.mjs': '// Cursor runs this\n',
    'ship/publish.test.mjs': provider,
    'loop/scripts/loop.py': 'after: $endCursor # .claude/skills\n',
  });
  try {
    const found = findings(root);
    assert.ok(!found.some((line) => line.startsWith('ship/publishers/')), found.join('\n'));
    for (const file of ['ship/publish.mjs:1:', 'ship/stamp.mjs:1:', 'ship/nested/tool.mjs:1:']) {
      assert.ok(found.some((line) => line.startsWith(file)), `${file} should fail:\n${found.join('\n')}`);
    }
    assert.ok(!found.some((line) => line.startsWith('ship/publish.test.mjs') || line.startsWith('loop/')), found.join('\n'));
    const run = spawnSync(process.execPath, [script, root], { encoding: 'utf8' });
    assert.equal(run.status, 1);
    assert.match(run.stderr, /ship\/publish\.mjs:1: a link to one provider/);
    const clean = tree({ 'ship/publishers/claude-artifact.mjs': provider, 'ship/publish.mjs': '// publishes through ship/publishers/\n' });
    try {
      assert.equal(spawnSync(process.execPath, [script, clean], { encoding: 'utf8' }).status, 0);
    } finally {
      rmSync(clean, { recursive: true, force: true });
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('the loop, the skills and the shared rules may not name a provider either', () => {
  const root = tree({
    'loop/scripts/step.py': '# hand this to Claude\n',
    'skills/propose/SKILL.md': 'Open it on claude.ai.\n',
    'skills/propose/source/README.md': 'Compiled from https://claude.ai/artifact/x\n',
    'ao/worker-rules.md': 'Use the Artifact tool.\n',
  });
  try {
    const found = findings(root);
    assert.ok(found.some((line) => line.startsWith('loop/scripts/step.py:1:')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('skills/propose/SKILL.md:1:')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('ao/worker-rules.md:1:')), found.join('\n'));
    assert.ok(!found.some((line) => line.includes('/source/')), 'a skill\'s provenance copy is kept as it was');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('the publish core names no harness, AO and Pi included; a publisher may', () => {
  const root = mkdtempSync(join(tmpdir(), 'ship-core-'));
  try {
    mkdirSync(join(root, 'ship', 'publishers'), { recursive: true });
    mkdirSync(join(root, 'libexec'));
    writeFileSync(join(root, 'ship', 'publish-review.mjs'), "if (env.AO_SESSION_ID) run('ao', ['report']);\n");
    writeFileSync(join(root, 'ship', 'review-link.mjs'), '// the link block\n');
    writeFileSync(join(root, 'libexec', 'ship-publish'), 'exec node ship/publish-review.mjs\n');
    writeFileSync(join(root, 'ship', 'publishers', 'ao.mjs'), "export const applies = (env) => Boolean(env.AO_SESSION_ID);\n");
    const found = coreFindings(root);
    assert.equal(found.length, 1);
    assert.match(found[0], /^ship\/publish-review\.mjs:1: one harness \(AO\) named in the core/);
    assert.deepEqual(coreFindings(process.cwd()), [], 'this checkout\'s core is clean');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('the loop calls no harness directly: only its adapter, loop/scripts/harness.py, may', () => {
  const root = tree({
    'loop/scripts/launch.py': "command = [ao_command(), 'spawn', '--project', p]\n",
    'loop/scripts/sweep.py': "run(['ao', 'session', 'ls', '--json'])\n",
    'loop/scripts/loop.py': "AO = os.environ.get('LOOP_AO')\n",
    'loop/scripts/dispatch.py': '# the harness in use starts it (harness.py)\n',
    'loop/loop.yaml': 'harness:\n  use: claude-project\n  ao:\n    agent:\n',
    'loop/scripts/harness.py': "# Agent Orchestrator and a Claude Code Project\nrun([ao_command(), 'session', 'ls', '--json'])\n",
    'loop/scripts/test_harness.py': "os.environ['LOOP_AO'] = '/nonexistent/ao'\n",
    'loop/scripts/after_merge.py': "ao('send', '--session', s)  # AO session close-out\n",
  });
  try {
    const found = coreFindings(root);
    for (const file of ['loop/scripts/launch.py:1: a direct AO call', 'loop/scripts/sweep.py:1: a direct AO call', 'loop/scripts/loop.py:1:']) {
      assert.ok(found.some((line) => line.startsWith(file)), `${file} should fail:\n${found.join('\n')}`);
    }
    for (const file of ['loop/scripts/dispatch.py', 'loop/loop.yaml', 'loop/scripts/harness.py', 'loop/scripts/test_harness.py', 'loop/scripts/after_merge.py']) {
      assert.ok(!found.some((line) => line.startsWith(file)), `${file} should pass:\n${found.join('\n')}`);
    }
    assert.ok(!findings(root).some((line) => line.startsWith('loop/scripts/harness.py')), 'the adapter may name a provider');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
