import test from 'node:test';
import assert from 'node:assert/strict';
import { allowed, denied, mergeAllowed, mergeDenied, toolCalls } from './cases.mjs';
import { existsSync, accessSync, constants } from 'node:fs';
import { isAllowedCommand, commandBlockReason, guardToolCall, hardenGitCommand, resolveFactoryStatus, shellWords, FACTORY_STATUS, ORCHESTRATOR_TOOLS, NESTED_TOOLS } from './policy.mjs';

test('factory-status is an orchestrator read command that runs software-factory bin/factory-status', () => {
  assert.equal(isAllowedCommand('factory-status --json'), true);
  assert.ok(existsSync(FACTORY_STATUS), FACTORY_STATUS);
  accessSync(FACTORY_STATUS, constants.X_OK);
  assert.equal(resolveFactoryStatus('factory-status --json 2>&1 | head -5'), `${FACTORY_STATUS} --json 2>&1 | head -5`);
  assert.equal(resolveFactoryStatus('ao session ls'), 'ao session ls');
  assert.match(commandBlockReason('factory-status --apply'), /factory-status takes only/u);
});

for (const command of allowed) test(`ALLOW ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of denied) test(`BLOCK ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));
for (const command of mergeAllowed) test(`ALLOW merge ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), true));
for (const command of mergeDenied) test(`BLOCK merge ${JSON.stringify(command)}`, () => assert.equal(isAllowedCommand(command), false));

test('merge block reasons give the pinned form', () => {
  assert.match(commandBlockReason('ao pr merge 90'), /--expected-head-sha <40 hex>/u);
  assert.match(commandBlockReason('gh pr merge 90 --squash'), /--match-head-commit <40 hex>/u);
});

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

test('orchestrator loadout: read tools plus codemode; scripts reach only the read tools', () => {
  assert.deepEqual(ORCHESTRATOR_TOOLS, ['read', 'bash', 'grep', 'find', 'ls', 'codemode']);
  assert.deepEqual(NESTED_TOOLS, ['read', 'bash', 'grep', 'find', 'ls']);
  for (const toolName of ORCHESTRATOR_TOOLS) {
    assert.equal(guardToolCall({ toolName, input: { command: 'pwd' } }), undefined);
  }
  for (const toolName of ['edit', 'write', 'tool_search', 'mcp__server__read', 'custom', 'powershell']) {
    assert.match(guardToolCall({ toolName, input: {} }).reason, /ao spawn/u);
    assert.match(guardToolCall({ toolName, input: {}, parentToolCallId: 'outer' }).reason, /inside codemode scripts.*ao spawn/su);
  }
  for (const command of [undefined, null, 3, 'npm test']) {
    assert.equal(guardToolCall({ toolName: 'bash', input: { command } }).block, true);
    assert.equal(guardToolCall({ toolName: 'bash', input: { command }, parentToolCallId: 'outer' }).block, true);
  }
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

test('nested bash uses exactly the direct bash policy', () => {
  for (const command of [...allowed, ...denied, ...mergeAllowed, ...mergeDenied]) {
    const direct = guardToolCall({ toolName: 'bash', input: { command } });
    const nested = guardToolCall({ toolName: 'bash', input: { command }, parentToolCallId: 'outer' });
    assert.deepEqual(nested, direct, command);
  }
});
