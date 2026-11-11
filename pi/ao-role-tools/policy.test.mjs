import test from 'node:test';
import assert from 'node:assert/strict';
import { allowed, denied } from './cases.mjs';
import { isAllowedCommand, guardToolCall, shellWords, ORCHESTRATOR_TOOLS } from './policy.mjs';

for (const command of allowed) test(`ALLOW ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of denied) test(`BLOCK ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));

test('shell words preserve multiline quoted payload and joined quote fragments', () => {
  assert.deepEqual(shellWords("ao send --message 'owner'\\''s choice\non two lines'"), ['ao', 'send', '--message', "owner's choice\non two lines"]);
});

test('only the five permitted tools pass, including for nested calls', () => {
  for (const toolName of ORCHESTRATOR_TOOLS) {
    assert.equal(guardToolCall({ toolName, input: { command: 'pwd' } }), undefined);
  }
  for (const toolName of ['edit', 'write', 'codemode', 'tool_search', 'mcp__server__read', 'custom', 'powershell']) {
    assert.match(guardToolCall({ toolName, input: {}, parentToolCallId: 'outer' }).reason, /ao spawn/u);
  }
  for (const command of [undefined, null, 3, 'npm test']) {
    assert.equal(guardToolCall({ toolName: 'bash', input: { command } }).block, true);
  }
});
