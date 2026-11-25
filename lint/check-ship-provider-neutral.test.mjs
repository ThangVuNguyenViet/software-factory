import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { CORE, coreFindings, findings, NOT_YET_NEUTRAL, WORKBENCH } from './check-ship-provider-neutral.mjs';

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

test('the loop and the skills may not name a provider either', () => {
  const root = tree({
    'loop/scripts/step.py': '# hand this to Claude\n',
    'skills/propose/SKILL.md': 'Open it on claude.ai.\n',
    'skills/propose/source/README.md': 'Compiled from https://claude.ai/artifact/x\n',
    'skills/propose/assets/verdict.md': 'Use the Artifact tool.\n',
  });
  try {
    const found = findings(root);
    assert.ok(found.some((line) => line.startsWith('loop/scripts/step.py:1:')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('skills/propose/SKILL.md:1:')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('skills/propose/assets/verdict.md:1:')), found.join('\n'));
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
    'loop/scripts/reactor.py': '# reads the Orchestrator event stream\n',
  });
  try {
    const found = coreFindings(root);
    for (const file of ['loop/scripts/launch.py:1: a direct AO call', 'loop/scripts/sweep.py:1: a direct AO call', 'loop/scripts/loop.py:1:', 'loop/scripts/after_merge.py:1:']) {
      assert.ok(found.some((line) => line.startsWith(file)), `${file} should fail:\n${found.join('\n')}`);
    }
    for (const file of ['loop/scripts/dispatch.py', 'loop/loop.yaml', 'loop/scripts/harness.py', 'loop/scripts/test_harness.py', 'loop/scripts/reactor.py']) {
      assert.ok(!found.some((line) => line.startsWith(file)), `${file} should pass:\n${found.join('\n')}`);
    }
    assert.ok(!findings(root).some((line) => line.startsWith('loop/scripts/harness.py')), 'the adapter may name a provider');
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('the core covers ship/, the ship command and its steps, the merge scripts and loop/, and this checkout\'s core is clean', () => {
  for (const path of ['ship', 'loop', 'bin/ship', 'libexec/ship-local', 'libexec/ship_review.py', 'libexec/shipgate.py', 'libexec/merge-button', 'libexec/merge-watch', 'bin/merge-button', 'bin/merge-watch']) {
    assert.ok(CORE.includes(path), `${path} is not in CORE`);
  }
  for (const [path, why] of Object.entries(NOT_YET_NEUTRAL)) assert.ok(why.length > 20, `${path} stays listed without a reason`);
  assert.deepEqual(coreFindings(repo), []);
});

test('the merge scripts in the core may not call AO directly', () => {
  const root = tree({
    'libexec/merge-button': "AO = os.environ.get('MERGE_BUTTON_AO') or 'ao'\nrun(AO, 'spawn', '--project', p)\n",
    'libexec/merge-watch': "def sessions():\n    return ao('session', 'ls', '--all', '--json')\n",
    'bin/ship': "result = ao('pr', 'merge', str(number))\n",
  });
  try {
    const found = coreFindings(root);
    for (const file of ['libexec/merge-button:1:', 'libexec/merge-button:2:', 'libexec/merge-watch:2:', 'bin/ship:1:']) {
      assert.ok(found.some((line) => line.startsWith(file)), `${file} should fail:\n${found.join('\n')}`);
    }
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test("Python's bytecode cache is not source: a .pyc a test run left behind fails neither check", () => {
  const root = tree({
    'loop/scripts/__pycache__/harness.cpython-312.pyc': 'ao spawn --project x; a Claude Code Project\n',
    'loop/scripts/__pycache__/step.cpython-312.pyc': '# hand this to Claude\n',
  });
  try {
    assert.deepEqual(findings(root), []);
    assert.deepEqual(coreFindings(root), []);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('Pane may be a dependency of the ship procedure and the loop; a single agent harness still may not (sf#287)', () => {
  assert.equal(WORKBENCH, 'Pane');
  const root = tree({
    'ship/run-step.mjs': "// Pane runs this step; a run needs Pane or its headless daemon.\nrun('runpane', ['profiles', 'launch', 'sf-ticket']);\n",
    'loop/scripts/launch.py': "# Pane's sf-ticket profile runs the ticket\nrun(['runpane', 'profiles', 'runs', '--json'])\n",
    'skills/propose/SKILL.md': 'Open the review card in Pane Approvals.\n',
    'ship/claude-step.mjs': '// Claude Code runs this step\n',
    'loop/scripts/ao-step.py': "run(['ao', 'session', 'ls', '--json'])\n",
    'ship/pi-step.mjs': 'if (env.PI_SESSION_ID) {}\n',
  });
  try {
    const found = [...findings(root), ...coreFindings(root)];
    for (const file of ['ship/run-step.mjs', 'loop/scripts/launch.py', 'skills/propose/SKILL.md']) {
      assert.ok(!found.some((line) => line.startsWith(file)), `${file} names only Pane and should pass:\n${found.join('\n')}`);
    }
    for (const file of ['ship/claude-step.mjs:1: one agent provider named', 'loop/scripts/ao-step.py:1: a direct AO call', 'ship/pi-step.mjs:1: one harness (Pi)']) {
      assert.ok(found.some((line) => line.startsWith(file)), `${file} should still fail:\n${found.join('\n')}`);
    }
    const run = spawnSync(process.execPath, [script, root], { encoding: 'utf8' });
    assert.equal(run.status, 1);
    assert.match(run.stderr, /may depend on Pane but on no single agent harness/);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});

test('a file git ignores is not source: only tracked and unignored files are read, wherever the ignored one sits', () => {
  const root = tree({
    '.gitignore': '*.pyc\nbuild/\n',
    'loop/scripts/harness.cpython-312.pyc': 'ao spawn --project x; a Claude Code Project\n',
    'ship/build/notes.txt': '# hand this to Claude\n',
    'loop/scripts/new.py': '# hand this to Claude\n',
  });
  try {
    assert.equal(spawnSync('git', ['init', '-q', root]).status, 0);
    const found = [...findings(root), ...coreFindings(root)];
    assert.ok(!found.some((line) => line.includes('.pyc') || line.includes('/build/')), found.join('\n'));
    assert.ok(found.some((line) => line.startsWith('loop/scripts/new.py:1:')), `an untracked file git does not ignore is read:\n${found.join('\n')}`);
  } finally {
    rmSync(root, { recursive: true, force: true });
  }
});
