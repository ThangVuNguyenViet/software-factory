import test from 'node:test';
import assert from 'node:assert/strict';
import { accessSync, constants, existsSync } from 'node:fs';
import { allowed, denied, mergeAllowed, mergeDenied, toolCalls } from './cases.mjs';
import {
  isAllowedCommand, commandBlockReason, guardToolCall, resolveFactoryCommand, shellWords, capToolOutput, isOrchestratorWorkspace,
  FACTORY_BIN, ORCHESTRATOR_TOOLS, OUTPUT_LIMIT,
} from './policy.mjs';

// factory-status arrives with software-factory PR 111; until then its rows are skipped, not failed.
const factoryStatus = existsSync(FACTORY_BIN['factory-status']);
const needsFactoryStatus = (command) => /^factory-status\b/u.test(command) && !factoryStatus;

for (const command of allowed) {
  test(`ALLOW ${JSON.stringify(command)}`, { skip: needsFactoryStatus(command) && 'libexec/factory-status (PR 111) not in this checkout' }, () => {
    assert.equal(commandBlockReason(command), undefined);
  });
}
for (const command of denied) test(`BLOCK ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));
for (const command of mergeAllowed) test(`ALLOW merge ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of mergeDenied) test(`BLOCK merge ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));

test('the orchestrator has bash and nothing else', () => {
  assert.deepEqual(ORCHESTRATOR_TOOLS, ['bash']);
  for (const toolName of ['read', 'grep', 'find', 'ls', 'codemode', 'edit', 'write', 'bash_job']) {
    assert.match(guardToolCall({ toolName, input: {} }).reason, /not available to the orchestrator.*ao spawn/su, toolName);
  }
});

test('every removed program is refused by name and points to a worker', () => {
  for (const program of ['read', 'grep', 'rg', 'find', 'ls', 'cat', 'git', 'gh', 'python', 'python3', 'node', 'jq', 'sqlite3', 'tail', 'head', 'less']) {
    assert.match(commandBlockReason(`${program} x`), new RegExp(`^${program} is not available to the orchestrator.*ao spawn`, 'su'), program);
  }
});

test('block reasons name the rejected part and the allowed form', () => {
  assert.match(commandBlockReason('ao status | head'), /Pipes are not allowed/u);
  assert.match(commandBlockReason('ao status > out'), /Redirection is not allowed except one trailing 2>&1/u);
  assert.match(commandBlockReason('ao status && ls'), /one command per call/u);
  assert.match(commandBlockReason('ao spawn --prompt "$(id)"'), /expansion/u);
  assert.match(commandBlockReason('ao browser screenshot'), /ao browser is not available.*orchestrator-status/su);
  assert.match(commandBlockReason('ao session history x'), /only ao session ls\|list\|get\|restore/u);
  assert.match(commandBlockReason('ao session get x --transcript 5'), /transcript is a worker's job/u);
  assert.match(commandBlockReason('ao pr merge 90'), /--expected-head-sha <40 hex>/u);
  assert.match(commandBlockReason('ao spawn --mode tui'), /owner rule O7/u);
  assert.match(commandBlockReason('orchestrator-status --json'), /orchestrator-status takes only/u);
  assert.match(commandBlockReason('factory-status --json'), /orchestrator-status, the short view/u);
  assert.match(commandBlockReason('ao session kill worker-1'), /owner rule O9.*session-archive --apply/su);
  assert.match(commandBlockReason('session-archive --pre-remove'), /session-archive needs a session id/u);
});

test('shell words keep a multiline quoted payload and joined quote fragments', () => {
  assert.deepEqual(shellWords("ao send --message 'owner'\\''s choice\non two lines'"), ['ao', 'send', '--message', "owner's choice\non two lines"]);
});

test('orchestrator-status and factory-status run software-factory\'s own copies', () => {
  assert.ok(existsSync(FACTORY_BIN['orchestrator-status']), FACTORY_BIN['orchestrator-status']);
  accessSync(FACTORY_BIN['orchestrator-status'], constants.X_OK);
  assert.equal(resolveFactoryCommand('orchestrator-status --project hackathon 2>&1'), `${FACTORY_BIN['orchestrator-status']} --project hackathon 2>&1`);
  assert.equal(resolveFactoryCommand('factory-status', { 'factory-status': '/x/libexec/factory-status' }), '/x/libexec/factory-status');
  assert.equal(resolveFactoryCommand('ao session ls'), 'ao session ls');
});

test('factory-status is refused, not run from PATH, while software-factory has no copy', () => {
  if (factoryStatus) return;
  assert.match(commandBlockReason('factory-status'), /not installed in this software-factory checkout/u);
});

for (const call of toolCalls) {
  test(`${call.allowed ? 'ALLOW' : 'BLOCK'} tool call: ${call.label}`, () => {
    const event = { toolName: call.toolName, input: structuredClone(call.input), ...(call.nested ? { parentToolCallId: 'outer' } : {}) };
    const result = guardToolCall(event);
    if (call.allowed) return assert.equal(result, undefined);
    assert.equal(result.block, true);
    assert.match(result.reason, /^Blocked: /u);
    if (call.reason) assert.match(result.reason, call.reason);
  });
}

test('every bash result the orchestrator gets is cut at OUTPUT_LIMIT characters', () => {
  assert.equal(capToolOutput({ content: [{ type: 'text', text: 'short' }] }), undefined);
  const long = 'x'.repeat(OUTPUT_LIMIT * 4);
  const patch = capToolOutput({ content: [{ type: 'text', text: long }] });
  const text = patch.content[0].text;
  assert.ok(text.startsWith('x'.repeat(OUTPUT_LIMIT)));
  assert.ok(text.length < OUTPUT_LIMIT + 250);
  assert.match(text, new RegExp(`output cut at ${OUTPUT_LIMIT} of ${OUTPUT_LIMIT * 4} characters.*orchestrator-status`, 'su'));
});

test('an AO orchestrator checkout is recognised from its path alone', () => {
  const data = '/Users/o/.ao/data';
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/orchestrator`, data), true);
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/orchestrator/apps/web`, `${data}/`), true);
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/hackathon-12`, data), false);
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/orchestrator`, data), false);
  assert.equal(isOrchestratorWorkspace('/tmp/worktrees/hackathon/orchestrator', data), false);
  assert.equal(isOrchestratorWorkspace(`${data}/worktrees/hackathon/orchestrator`, undefined), false);
});
