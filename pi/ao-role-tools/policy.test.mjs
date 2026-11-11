import test from 'node:test';
import assert from 'node:assert/strict';
import { allowed, denied } from './cases.mjs';
import { isAllowedCommand, commandBlockReason, guardToolCall, hardenGitCommand, shellWords, ORCHESTRATOR_TOOLS } from './policy.mjs';

for (const command of allowed) test(`ALLOW ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of denied) test(`BLOCK ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));

test('shell words preserve multiline quoted payload and joined quote fragments', () => {
  assert.deepEqual(shellWords("ao send --message 'owner'\\''s choice\non two lines'"), ['ao', 'send', '--message', "owner's choice\non two lines"]);
});

test('block reasons name the rejected part and the allowed form', () => {
  const reason = (command) => guardToolCall({ toolName: 'bash', input: { command } }).reason;
  assert.match(reason('ao status > out'), /Redirection is not allowed.*2>&1.*Pipes go only into head, tail, grep, rg, jq, wc, sort, uniq, cut/su);
  assert.match(reason('ao status | tee out'), /tee cannot follow a pipe.*head, tail/su);
  assert.match(reason('ao status | head -20 notes.txt'), /reads piped input only/u);
  assert.match(reason('ao status && touch f'), /one command per call/u);
  assert.match(reason('ao spawn --prompt "$(id)"'), /expansion/u);
  assert.match(reason('gh api repos/o/r -X POST'), /only GET/u);
  assert.match(reason('git checkout main'), /git checkout is not allowed.*read-only/su);
  assert.match(reason('python3 -c 1'), /python3 is not available.*ao spawn/su);
  for (const command of ['ao status > out', 'ao status | tee out', 'ao status | head x', 'ao status && ls', 'git status --made-up']) {
    assert.doesNotMatch(commandBlockReason(command), /ao spawn/u, command);
  }
  assert.match(guardToolCall({ toolName: 'edit', input: {} }).reason, /edit is not available.*ao spawn/su);
});

test('git hardening keeps 2>&1 and filters', () => {
  assert.equal(
    hardenGitCommand('git log --oneline 2>&1 | head -n 5'),
    'git --no-pager -c core.fsmonitor\\=false log --no-ext-diff --no-textconv --oneline 2>&1 | head -n 5',
  );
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
