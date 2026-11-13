// Shared with the owner-facing evidence: these exact cases run under node --test.
const SHA = '0123456789abcdef0123456789abcdef01234567';
const URL = 'https://github.com/ThangVuNguyenViet/software-factory/pull/90';
// Merges the owner approved: only the pinned forms pass.
// Merges the owner approved: only the pinned ao form passes.
export const mergeAllowed = [
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA}`,
  `ao pr merge 90 --expected-head-sha ${SHA} --url ${URL}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} 2>&1`,
];
export const mergeDenied = [
  'ao pr merge 90', `ao pr merge 90 --url ${URL}`, `ao pr merge 90 --expected-head-sha ${SHA}`,
  `ao pr merge --url ${URL} --expected-head-sha ${SHA}`,
  `ao pr merge 91 --url ${URL} --expected-head-sha ${SHA}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA.slice(0, 39)}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA}0`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA.toUpperCase()}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha=${SHA}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} --admin`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} --url ${URL}`,
  `ao pr merge 90 --url http://github.com/o/r/pull/90 --expected-head-sha ${SHA}`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA}; git push`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} > out`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} | tail -5`,
  `ao pr merge 90 --url ${URL} --expected-head-sha ${SHA} && gh pr merge 91`,
  `ao pr resolve-comments 90`,
  // gh is a worker's tool now, the pinned gh merge included.
  `gh pr merge 90 --squash --match-head-commit ${SHA}`, 'gh pr merge 90',
  `gh api repos/o/r/pulls/90/merge -X PUT -f sha=${SHA}`,
  'git push origin main', 'git merge origin/main', 'sh -c ls', 'python3 -c 1',
];
// The orchestrator delegates and keeps status: these, and nothing else.
export const allowed = [
  // Delegating.
  'ao spawn --project hackathon --name "Fix login" --prompt "Build the UI; compare A && B | C > D (keep scope)"',
  "ao send --session worker-1 --message 'First line\nSecond line; $(literal) `literal`'",
  'ao spawn --prompt "First line\nSecond line with \\"quotes\\""'.replaceAll('\\\\', '\\'),
  "ao send --session w --message 'owner'\\''s choice'",
  'ao send --session w --message "literal \\$(date) and \\`date\\`"',
  'ao send --session w --message a\\;b',
  "ao spawn --prompt 'Fix bug' 2>&1",
  'ao report --checkpoint --note "Two workers running"',
  // Status.
  'orchestrator-status', 'orchestrator-status --project hackathon', 'orchestrator-status --project braise --project paino --hours 48',
  'orchestrator-status 2>&1', 'factory-status', 'factory-status --project hackathon --hours 48',
  'ao status', 'ao status 2>&1', 'ao session ls', 'ao session ls --json', 'ao session list', 'ao session get worker-1 --json',
  'ao session restore worker-1',
  // O9: retire a worker through session-archive, which saves its unsaved work first.
  'session-archive worker-1', 'session-archive --apply worker-1', 'session-archive --apply --json worker-1 worker-2',
  'ao review ls worker-1', 'ao review trigger worker-1', 'ao review cancel worker-1',
  'ao project ls', 'ao project get hackathon --json',
];
export const denied = [
  // Reading, searching and inspecting belong to workers.
  'ls -la', 'ls', 'pwd', 'cat README.md', 'head -5 README.md', 'tail -f /tmp/log', 'rg pattern', 'grep -r x .', 'find . -name x',
  'git status --short', 'git log --oneline -10', 'git diff --stat', 'git show HEAD:README.md',
  'gh pr view 556', 'gh pr checks 596 --required', 'gh pr diff 42', 'gh pr list', 'gh issue list', 'gh api repos/o/r',
  'node --test', 'node -e 1', 'python3 tests.py', 'python -c 1', 'npm test', 'curl https://example.com', 'jq . x.json',
  'sqlite3 ~/.ao/data/ao.db', 'journalctl -u carehub-inbox', 'open README.md',
  // ao commands that read transcripts, logs or files, or act on things directly.
  'ao session get worker-1 --transcript 20', 'ao session get worker-1 --transcript=20',
  'ao session get worker-1 --transcript 1 --before 120 --cap 0', 'ao session history worker-1', 'ao session top',
  'ao session rename worker-1 x', 'ao session claim-pr 42', 'ao session cleanup', 'ao session delete worker-1', 'ao session',
  'ao browser screenshot', 'ao preview README.md', 'ao render page.html', 'ao artifact add x', 'ao review submit worker-1',
  'ao cue create', 'ao project add .', 'ao project set-config x --model y', 'ao project rm x', 'ao doctor', 'ao stop', 'ao start',
  'ao automation list', 'ao agent ls', 'ao orchestrator ls', 'ao version', 'ao', 'ao --help',
  // factory-status: read flags only, and no full JSON into context.
  'factory-status --json', 'factory-status --apply', 'factory-status --project', 'factory-status --project "a b"',
  'factory-status --hours x', 'factory-status extra', 'orchestrator-status --json', 'orchestrator-status --project',
  'bin/factory-status', './orchestrator-status', '/usr/bin/orchestrator-status',
  // Wrappers, paths and environment tricks.
  'bash -c "ao session ls"', 'env ao session ls', '/usr/bin/ao session ls', 'command ao session ls',
  'AO_SESSION_ID=x ao session ls', 'sh -c ao', 'exec ao status',
  // Pipes, chaining, redirection and expansion.
  'ao status | head -20', 'ao status 2>&1 | head -20', 'ao session ls --json | jq -r ".[].id"', 'orchestrator-status | grep hackathon',
  'ao session ls; npm test', 'ao session ls && npm test', 'ao session ls || npm test', 'ao session ls | bash', 'ao session ls &',
  'ao session ls > out', 'ao session ls < in', 'ao status 2>&1 > out', 'ao status 2>/dev/null', 'ao status 1>&2',
  'ao status 2>&1x', 'ao status |& head', 'ao status 2>&1 2>&1',
  'ao session ls\nnode --test', 'ao session ls\rnode --test',
  'ao spawn --prompt "$(npm test)"', 'ao spawn --prompt "`npm test`"',
  'ao $(echo session) ls', 'ao ${CMD}', 'ao $CMD', 'ao $\'session\' ls',
  'ao session ls # comment', 'ao spawn --prompt "unterminated',
  "ao send --message 'unterminated", 'ao session ls\\',
  'ao session ls\\\nnode --test', 'ao <(node --test)', 'ao session ls (pwd)',
  'a* session ls', '{ao,node} session ls', 'ao\0session ls', '',
  // O9: no plain kill; session-archive only with its own flags and a session id.
  'ao session kill worker-1', 'session-archive', 'session-archive --apply', 'session-archive --pre-remove',
  'session-archive --worktree /tmp x', 'bin/session-archive --apply x',
  // O7: no Terminal-mode Pi sessions.
  'ao spawn --mode tui --name x --prompt y', 'ao spawn --mode=tui --name x',
];

// Tool calls the orchestrator guard sees. `nested` calls come from inside a
// codemode script (Pi sets parentToolCallId); bash input goes through the same
// command policy as a direct call. Each row runs in policy.test.mjs, and
// `script` rows also run in a real Pi session (e2e.test.mjs).
export const toolCalls = [
  { label: 'bash ao status', toolName: 'bash', input: { command: 'ao status' }, allowed: true },
  { label: 'bash orchestrator-status', toolName: 'bash', input: { command: 'orchestrator-status' }, allowed: true },
  { label: 'read', toolName: 'read', input: { path: 'README.md' }, allowed: false, reason: /read is not available to the orchestrator/u },
  { label: 'grep', toolName: 'grep', input: { pattern: 'x' }, allowed: false, reason: /grep is not available/u },
  { label: 'find', toolName: 'find', input: { pattern: '*.md' }, allowed: false, reason: /find is not available/u },
  { label: 'ls', toolName: 'ls', input: {}, allowed: false, reason: /ls is not available/u },
  { label: 'codemode', toolName: 'codemode', input: { code: 'return 1' }, allowed: false, reason: /codemode is not available/u },
  { label: 'edit', toolName: 'edit', input: { path: 'f', edits: [] }, allowed: false },
  { label: 'write', toolName: 'write', input: { path: 'f', content: '' }, allowed: false },
  { label: 'bash_job', toolName: 'bash_job', input: { action: 'status' }, allowed: false, reason: /bash_job is not available to the orchestrator/u },
  { label: 'MCP tool', toolName: 'mcp__dev-radius__search', input: {}, allowed: false },
  { label: 'tool_search', toolName: 'tool_search', input: {}, allowed: false },
  { label: 'Task subagent', toolName: 'Task', input: {}, allowed: false },
  // Codemode is gone; a call that still arrives nested (another extension's script) is refused, even for bash.
  { label: 'nested bash ao status', toolName: 'bash', nested: true, input: { command: 'ao status' }, allowed: false, reason: /called from inside another tool/u },
  { label: 'nested read', toolName: 'read', nested: true, input: { path: 'README.md' }, allowed: false, reason: /called from inside another tool/u },
  // Exact names only.
  { label: 'alias Bash', toolName: 'Bash', input: { command: 'ao status' }, allowed: false },
  { label: 'alias bash_', toolName: 'bash_', input: { command: 'ao status' }, allowed: false },
  { label: 'alias mcp__shell__bash', toolName: 'mcp__shell__bash', input: { command: 'ao status' }, allowed: false },
  { label: 'missing tool name', toolName: undefined, input: {}, allowed: false },
  // Background jobs are worker-only.
  { label: 'bash background: true', toolName: 'bash', input: { command: 'ao status', background: true }, allowed: false, reason: /background jobs are for workers/u },
  { label: 'bash yield_after', toolName: 'bash', input: { command: 'ao status', yield_after: 5 }, allowed: false, reason: /background jobs are for workers/u },
  { label: 'bash background: false', toolName: 'bash', input: { command: 'ao status', background: false }, allowed: false, reason: /background jobs are for workers/u },
  { label: 'bash cat a log', toolName: 'bash', input: { command: 'cat ~/.ao/data/logs/daemon.log' }, allowed: false },
  { label: 'bash git log', toolName: 'bash', input: { command: 'git log --oneline' }, allowed: false, reason: /git is not available/u },
];
