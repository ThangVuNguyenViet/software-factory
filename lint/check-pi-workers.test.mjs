import assert from 'node:assert/strict';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { findings, problem } from './check-pi-workers.mjs';

const repo = fileURLToPath(new URL('..', import.meta.url));

test('nothing in this checkout names claude or codex as a worker harness', () => {
  assert.deepEqual(findings(repo), []);
});

test('a profile with harness claude fails, and so do launch commands and briefs that name it', () => {
  assert.ok(problem('harness: claude'));
  assert.ok(problem('  runs: codex/gpt-5'));
  assert.ok(problem('runpane agents start --repo r --name n --agent claude --yes'));
  assert.ok(problem('runpane profiles launch sf-ticket --harness claude'));
  assert.ok(problem('Start the worker on Claude Code in a new pane'));
});

test('Pi passes, and so does talking about Claude models run through Pi', () => {
  assert.ok(!problem('harness: pi'));
  assert.ok(!problem('    runs: pi/anthropic/claude-sonnet-5-5'));
  assert.ok(!problem('runpane agents start --agent pi --name n'));
  assert.ok(!problem('runpane ask --agent claude "is this right?"'));
});
