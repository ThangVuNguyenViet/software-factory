import test from 'node:test';
import assert from 'node:assert/strict';
import { allowed, denied } from './cases.mjs';
import { isAllowedCommand, guardToolCall, isOrchestratorWorkspace, shellWords, ORCHESTRATOR_TOOLS } from './policy.mjs';

for (const command of allowed) test(`ALLOW ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of denied) test(`BLOCK ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));

test('shell words preserve multiline quoted payload and joined quote fragments', () => {
  assert.deepEqual(shellWords("ao send --message 'owner'\\''s choice\non two lines'"), ['ao', 'send', '--message', "owner's choice\non two lines"]);
});

test('block reasons name the rejected part and point to delegation', () => {
  const reason = (command) => guardToolCall({ toolName: 'bash', input: { command } }).reason;
  assert.match(reason('gh pr view 556'), /gh is not available.*ao spawn.*ao send/su);
  assert.match(reason('ls -la'), /ls is not available.*Bash runs one ao command/su);
  assert.match(reason('ao browser screenshot'), /ao browser is not available.*ao spawn/su);
  assert.match(reason('ao session history worker-1'), /only ao session ls\|list\|get/u);
  assert.match(reason('ao session get w --transcript 5'), /transcript.*ao send/su);
  assert.match(reason('ao status | head'), /Pipes are not allowed/u);
  assert.match(reason('ao status > out'), /Redirection is not allowed/u);
  assert.match(reason('ao status && ls'), /one command per call/u);
  assert.match(reason('ao spawn --prompt "$(id)"'), /expansion/u);
});

test('only bash passes, including for nested calls', () => {
  assert.deepEqual(ORCHESTRATOR_TOOLS, ['bash']);
  assert.equal(guardToolCall({ toolName: 'bash', input: { command: 'ao status' } }), undefined);
  for (const toolName of ['read', 'grep', 'find', 'ls', 'edit', 'write', 'codemode', 'tool_search', 'mcp__server__read', 'custom', 'powershell']) {
    assert.match(guardToolCall({ toolName, input: {}, parentToolCallId: 'outer' }).reason, new RegExp(`${toolName} is not available.*ao spawn`, 'su'));
  }
  for (const command of [undefined, null, 3, 'npm test']) {
    assert.equal(guardToolCall({ toolName: 'bash', input: { command } }).block, true);
  }
});

test('orchestrator workspace is recognized from the AO checkout path', () => {
  const data = '/Users/me/.ao/data';
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/orchestrator/hackathon-orchestrator`, data), true);
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/orchestrator`, `${data}/`), true);
  for (const cwd of [`${data}/worktrees/hackathon/hackathon-104`, `${data}/worktrees/orchestrator`, `${data}/worktrees/standalone/sessions/standalone-16`, '/tmp/orchestrator/x', `${data}x/worktrees/p/orchestrator`]) {
    assert.equal(isOrchestratorWorkspace(cwd, data), false, cwd);
  }
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/p/orchestrator`, undefined), false);
  assert.equal(isOrchestratorWorkspace(undefined, data), false);
});
