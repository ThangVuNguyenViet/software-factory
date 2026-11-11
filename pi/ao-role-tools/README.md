# AO role tools for Pi

An opt-in Pi package. Nothing here installs it or changes personal Pi settings.
The owner can load this directory as a package when ready for live verification.
Use an absolute local path in `~/.pi/agent/settings.json` → `packages`; relative
paths resolve from the settings file, not the shell's working directory.

## Behavior

At `session_start`, no `AO_SESSION_ID` means no changes. Otherwise the extension
executes `ao session get <id> --json` without a shell (10-second timeout), reads
`session.kind` from the CLI envelope (or `kind` from a direct record), and:

- **Worker:** adds `codemode`, preserving the active tools. Pi must have the
  codemode tool registered; `setActiveTools` ignores unknown tools.
- **Orchestrator:** selects only `read`, `bash`, `grep`, `find`, `ls`.
  A separate `tool_call` guard denies every other tool even if another extension
  later activates it. It also checks nested calls and every bash command.
- **Lookup error, bad JSON or unknown role:** leaves the loadout unchanged and
  notifies the user. This deliberate fail-open behavior keeps sessions usable;
  `/reload` retries lookup. Do not assume enforcement after a warning.

Bash accepts one allowed command, optionally followed by one trailing `2>&1`
and pipes into stdin-only read filters: `head`, `tail`, `grep`, `rg`, `jq`, `wc`,
`sort`, `uniq`, `cut` (no file arguments; output and file-reading options such as
`sort -o`, `grep -f`, `rg --pre`, `jq -f`, `tail -f` are denied). For example,
`ao status 2>&1 | head -20` is allowed. The allowed commands are `ao ...`, `gh issue ...`, `gh pr view|list|diff|checks ...`,
GET-only `gh api` without request fields/input, inspection-only `git
status|log|show|diff|branch`, `ls`, or `pwd`. Git options are conservatively
allowlisted; branch creation/deletion/renaming and output-file flags are denied.
Permitted Git commands disable the pager and fsmonitor; diff-producing commands
also disable external diff and textconv.

Block reasons name the rejected part and the allowed form (for example: redirection,
a non-filter after a pipe, a file argument to a filter, chaining, expansion, a
write-capable `gh`/`git` form). Only unavailable programs, non-read-only `gh`/`git`
subcommands and non-orchestrator tools say to delegate via `ao spawn`.

`shell-quote` tokenizes words after a quote-aware lexical pass accepts only
unquoted `|` and the first command's trailing `2>&1`, and excludes other shell
operators, redirection, comments, expansions, unquoted globs/braces, malformed
quotes and line continuations. Single/double quoted multiline prompts and
literal escaped operators pass. `$()` and backticks inside double quotes still
execute in bash, so they are denied; inside single quotes they are literal.
Variable expansion is intentionally denied: use explicit ids. Executable paths,
wrappers, environment assignments and Git global-option prefixes are denied.

## Verified interception boundary

Checked against the installed AO Pi v2 distribution, using its
[extension docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md)
and [codemode docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/codemode.md),
and the installed implementation:

- `dist/extensions/codemode/execute.js`: sandbox tools call
  `ctx.executeTool(tool.name, args, ...)`.
- `dist/core/agent-session.js`: `_executeNestedToolCall` invokes `runToolCall`
  with `beforeToolCall: ... _beforeToolCall(..., parentId)`; `_beforeToolCall`
  emits `tool_call`. **Codemode cannot bypass this guard to reach bash.** The
  orchestrator's outer codemode call is blocked too. QuickJS itself has no Node,
  filesystem or process APIs.
- MCP/deferred tools may remain callable while inactive. Selection alone is
  not enforcement: the call-time name guard blocks those paths, including
  `tool_search` and arbitrary extension tool names.
- **Other paths can bypass `tool_call`:** user `!`/`!!` uses `user_bash`, not
  `tool_call`; trusted extensions can call `pi.exec`, Node APIs, or raw tool
  implementations directly. Later hooks can mutate already-checked input, and
  extensions may override permitted built-in names. These are trusted runtime
  code, not an OS sandbox. Review installed extensions and their load order.
- `ao ...` and `gh issue ...` are intentionally broad capabilities, not read-only
  APIs. AO can spawn executable workers and change configuration. This guard
  prevents direct implementation tools; the role rules still govern delegation,
  scope approval and use of AO. It does not enforce research quality or owner
  approval mechanically. Shell startup files, binaries and the host remain trusted.

Tests cover policy decisions and extension lifecycle with a fake Pi API; source
inspection above verifies routing, not a live model session. The owner performs
live verification after loading the package. No global installation is performed.

## Checks and rollback

From this directory: `npm ci --ignore-scripts --legacy-peer-deps` then
`node --test *.test.mjs` (Node 22.18+ for native TypeScript stripping; CI uses 26).
`ship.json` runs the same checks. `cases.mjs` is the executed allow/deny table used
by the visual review page. There is one runtime dependency, pinned with a lockfile.

Rollback: remove this package entry from `~/.pi/agent/settings.json` → `packages`
and reload/restart Pi. Clear only the software-factory project's
`orchestratorRulesFile` and `agentRulesFile` fields (empty file flags), preserving
other configuration. Rule files are loaded from the spawned checkout: until this
PR is available there, the configured paths may be absent. Do not merge to enable
them without the owner's separate approval.
