// Shared with the owner-facing evidence: these exact cases run under node --test.
export const allowed = [
  // Routing work to workers.
  'ao spawn --project hackathon --prompt "Build the UI; compare A && B | C > D (keep scope)"',
  "ao send --session worker-1 --message 'First line\nSecond line; $(literal) `literal`'",
  'ao spawn --prompt "First line\nSecond line with \\"quotes\\""'.replaceAll('\\\\', '\\'),
  "ao send --message 'owner'\\''s choice'",
  'ao send --message "literal \\$(date) and \\`date\\`"',
  'ao send --message a\\;b',
  "ao spawn --prompt 'Fix bug' 2>&1",
  // Status of workers, reviews and projects.
  'ao status', 'ao status 2>&1',
  'ao session ls --json', 'ao session get worker-1 --json',
  'ao session kill worker-1', 'ao session restore worker-1',
  'ao session resume-agent worker-1', 'ao session exit-agent worker-1',
  'ao session claim-pr worker-1 42', 'ao session rename worker-1 "Fix login"',
  'ao orchestrator ls', 'ao project ls', 'ao project get hackathon --json', 'ao agent ls',
  'ao review ls worker-1', 'ao review trigger worker-1', 'ao review cancel worker-1',
  'ao automation list', 'ao report --checkpoint "Two workers running"', 'ao version',
  // Usage text never runs anything.
  'ao --help', 'ao help spawn', 'ao spawn --help', 'ao session -h',
];
export const denied = [
  // Research, inspection and implementation belong to workers.
  'ls -la', 'pwd', 'cat README.md', 'rg pattern', 'grep -r x .', 'find . -name x',
  'gh pr view 556', 'gh pr checks 596 --required', 'gh pr diff 42', 'gh issue list', 'gh api repos/o/r',
  'git status --short', 'git log --oneline -10', 'git diff --stat',
  'node --test', 'python3 tests.py', 'npm test', 'curl https://example.com',
  // ao commands that inspect or act on things directly.
  'ao browser screenshot', 'ao preview README.md', 'ao render page.html', 'ao artifact add x',
  'ao pr merge 42', 'ao cue create', 'ao project add .', 'ao project set-config x',
  'ao project rm x', 'ao review submit worker-1', 'ao doctor', 'ao stop', 'ao start',
  'ao session history worker-1', 'ao session history help',
  'ao session get worker-1 --transcript 20', 'ao session get worker-1 --transcript=20',
  'ao session get worker-1 --transcript 1 --before 120 --cap 0', 'ao session',
  'ao --version', 'ao browser --help',
  // Wrappers, paths and environment tricks.
  'bash -c "ao session ls"', 'env ao session ls', '/usr/bin/ao session ls', 'command ao session ls',
  'AO_SESSION_ID=x ao session ls', 'sh -c ao',
  // Pipes, chaining, redirection and expansion.
  'ao status | head -20', 'ao status 2>&1 | head -20', 'ao session ls --json | jq -r ".[].id"',
  'ao session ls; npm test', 'ao session ls && npm test',
  'ao session ls || npm test', 'ao session ls | bash', 'ao session ls &',
  'ao session ls > out', 'ao session ls < in', 'ao status 2>&1 > out', 'ao status 2>/dev/null',
  'ao status 1>&2', 'ao status 2>&1x', 'ao status |& head',
  'ao session ls\nnode --test', 'ao session ls\rnode --test',
  'ao spawn --prompt "$(npm test)"', 'ao spawn --prompt "`npm test`"',
  'ao $(echo session) ls', 'ao ${CMD}', 'ao $CMD', 'ao $\'session\' ls',
  'ao session ls # comment', 'ao spawn --prompt "unterminated',
  "ao send --message 'unterminated", 'ao session ls\\',
  'ao session ls\\\nnode --test', 'ao <(node --test)', 'ao session ls (pwd)',
  'a* session ls', '{ao,node} session ls', 'ao\0session ls', '',
];
