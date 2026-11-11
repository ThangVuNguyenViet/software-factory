# AO role tools for Pi

An opt-in Pi package. Nothing here installs it or changes personal Pi settings.
The owner can load this directory as a package when ready for live verification.
Use an absolute local path in `~/.pi/agent/settings.json` → `packages`; relative
paths resolve from the settings file, not the shell's working directory.

## Behavior

The orchestrator only routes work. It cannot read files, search, inspect PRs or
git, or run anything except AO commands that start, message, check on or stop
workers. Research, checks and explanations go to a worker through `ao spawn` or
`ao send`, and workers report back on their own.

At `session_start`, no `AO_SESSION_ID` means no changes. Otherwise the extension
executes `ao session get <id> --json` without a shell (10-second timeout), reads
`session.kind` from the CLI envelope (or `kind` from a direct record), and:

- **Orchestrator:** selects only `bash`. A session counts as the orchestrator
  when AO says so **or** when Pi runs inside an AO orchestrator checkout
  (`$AO_DATA_DIR/worktrees/<project>/orchestrator/…`). The path check is local
  and needs no AO call, so the orchestrator stays restricted even when the
  lookup fails. A separate `tool_call` guard denies every other tool, including
  nested and later-activated ones, and checks every bash command.
- **Worker:** adds `codemode`, preserving the active tools. Pi must have the
  codemode tool registered; `setActiveTools` ignores unknown tools.
- **Lookup error, bad JSON or unknown role outside an orchestrator checkout:**
  leaves the loadout unchanged and notifies the user; `/reload` retries.

Bash accepts exactly one `ao` command, optionally followed by one trailing
`2>&1`. Pipes, chaining, other redirection, expansion and unquoted globs are
denied. Allowed: `ao spawn`, `ao send`, `ao status`, `ao report`, `ao version`,
`ao automation …`, `ao session ls|list|get|kill|restore|rename|exit-agent|resume-agent|claim-pr|cleanup`,
`ao orchestrator ls`, `ao project ls|get`, `ao agent ls`,
`ao review ls|trigger|cancel`, plus `ao help …` and `--help`/`-h` on those.
`ao session get` with `--transcript`, `--before` or `--cap`, and
`ao session history`, are denied: reading a worker's conversation is checking
its work. Everything else (`ao browser`, `ao preview`, `ao render`,
`ao artifact`, `ao pr`, `ao cue`, project changes, app control, and every
non-`ao` program such as `ls`, `gh`, `git`, `rg`, `cat`) is denied with a reason
that says to delegate.

Block reasons name the rejected part. Program and subcommand denials say to
delegate via `ao spawn` or `ao send`.

`shell-quote` tokenizes words after a quote-aware lexical pass that rejects
operators, redirection, comments, expansions, unquoted globs/braces, malformed
quotes and line continuations. Single- and double-quoted multiline prompts and
literal escaped operators pass. `$()` and backticks inside double quotes still
execute in bash, so they are denied; inside single quotes they are literal.
Executable paths, wrappers and environment assignments are denied.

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
- `ao spawn`, `ao send` and `ao automation` are intentionally broad: AO can
  spawn executable workers. This guard prevents direct implementation and
  inspection; the role rules still govern what gets delegated and owner
  approval. Shell startup files, binaries and the host remain trusted.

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
