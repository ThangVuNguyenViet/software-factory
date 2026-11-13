# AO role tools for Pi

An opt-in Pi package. Nothing here installs it or changes personal Pi settings.
The owner can load this directory as a package when ready for live verification.
Use an absolute local path in `~/.pi/agent/settings.json` → `packages`; relative
paths resolve from the settings file, not the shell's working directory.
Pi loads the package from that path on every session start: a change takes
effect when the checkout at that path has it (pull, then `/reload` or a new
session). Run `npm ci --ignore-scripts --legacy-peer-deps` there once;
`@earendil-works/pi-coding-agent` is supplied by the host Pi, not installed.

## Behavior

At `session_start`, no `AO_SESSION_ID` means no changes. Otherwise the extension
executes `ao session get <id> --json` without a shell (10-second timeout), reads
`session.kind` from the CLI envelope (or `kind` from a direct record), and:

- **Worker:** adds `codemode`, preserving the active tools.
- **Orchestrator:** selects only `read`, `bash`, `grep`, `find`, `ls`, `codemode`.
  A separate `tool_call` guard denies every other tool even if another extension
  later activates it, and checks every bash command.
- **Codemode scripts (orchestrator):** each `tools.<name>()` call reaches the
  same guard as a nested call. Scripts may call only `read`, `bash`, `grep`,
  `find`, `ls`; nested `bash` goes through the same command policy as a direct
  call (including git hardening). Nested `write`, `edit`, `codemode`, MCP,
  `tool_search` and any other name are blocked, and the script's `await`
  rejects with the block reason (`Promise.allSettled` keeps the allowed results).
- **Registering codemode:** the Pi CLI loads codemode as a built-in extension.
  SDK hosts do not: AO's pi-acp (0.17.1) builds sessions with
  `createAgentSession` and no built-in extensions, so `codemode` was never
  registered and `setActiveTools` silently ignored it; workers did not get
  codemode. When `codemode` is not registered, the extension now registers
  Pi's own `createCodemodeExtension()` (imported statically from the host's Pi
  package) before selecting tools. If that fails it warns and keeps the guard.
- **Lookup error, bad JSON or unknown role:** leaves the loadout unchanged and
  notifies the user. This deliberate fail-open behavior keeps sessions usable;
  `/reload` retries lookup. Do not assume enforcement after a warning.

Bash accepts one allowed command, optionally followed by one trailing `2>&1`
and pipes into stdin-only read filters: `head`, `tail`, `grep`, `rg`, `jq`, `wc`,
`sort`, `uniq`, `cut` (no file arguments; output and file-reading options such as
`sort -o`, `grep -f`, `rg --pre`, `jq -f`, `tail -f` are denied). For example,
`ao status 2>&1 | head -20` is allowed. The allowed commands are `ao ...` (with `ao pr merge` only in the pinned form below), `gh issue ...`, `gh pr view|list|diff|checks ...`, the pinned `gh pr merge` below,
GET-only `gh api` without request fields/input, inspection-only `git
status|log|show|diff|branch`, `ls`, or `pwd`. Git options are conservatively
allowlisted; branch creation/deletion/renaming and output-file flags are denied.
Permitted Git commands disable the pager and fsmonitor; diff-producing commands
also disable external diff and textconv.

### Merges the owner approved (orchestrator only)

The orchestrator merges a PR after the owner clicks Merge, so two merge forms
pass, and only when pinned to the reviewed head:

- `ao pr merge <N> --url https://github.com/<owner>/<repo>/pull/<N> --expected-head-sha <40 hex>`
- `gh pr merge <N> --squash --match-head-commit <40 hex>` (the fallback when AO's
  merge cannot run)

Each flag must appear exactly once, with its value as the next word. The url must
name the same PR number, and the sha must be 40 lowercase hex characters. Every
other flag is refused (`--admin`, `--auto`, `--delete-branch`, `--merge`,
`--rebase`, `--body`, `=`-joined values), and so is a merge without the pin, any
other `gh pr` write, any other `gh` subcommand, non-GET `gh api`, git writes, and
chaining, redirection or a pipe into a non-filter. Nested codemode bash uses the
same policy. The worker gate is unchanged: workers still cannot merge (W5, C4).

Risk: the orchestrator can now merge any PR it names, in any repository on
github.com, without a human in the loop at call time. The pin means it can only
merge the exact commit it names, so a push after the owner's review makes the
merge fail rather than land unreviewed code. The guard checks the form, not
whether the owner approved that sha. That stays a role rule.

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

## Worker gate (owner rules)

`worker-gate.mjs` is the worker's `tool_call` guard; `role-tools.ts` calls it for
every worker tool call, nested codemode calls included. It refuses:

- **UI before research (O1, O2).** Writing a UI file: a `write`/`edit`, a bash
  redirection, `tee`, or a `cp`/`mv` destination, until the session's research
  folder (`$AO_DATA_DIR/artifacts/$AO_SESSION_ID/research[/<topic>]/references.json`)
  lists at least 3 references, each with an http(s) `url`, a `screenshot` file that
  exists (relative to the JSON), and one-line `takeaway` and `avoid`. UI files are
  the project's `ship.json` → `ui.globs` (repository globs such as
  `"apps/*/src/screens/**"`) and every `.html` written into the session artifact
  folder. `ui.exempt` adds files that are not UI; review pages (`review*.html`,
  `*-review.html`), tests and `research/**` are always exempt; `ui.minReferences`
  raises the minimum. The block names the missing file and `procedures/ui-research`.
  hackathon-138's first landing page is the replay test, written in the artifact
  folder and in the app's `ui.globs`.
  - **Viewing is never gated.** `ao preview`, `ao render`, `ao artifact add` and
    `ao report --artifact` only show a file that already exists, so they need no
    `references.json`. The write that built the page was the gated step (owner,
    2026-11-12; nestle-vn-11 and nestle-vn-12 were refused showing a finished
    walkthrough and explainer before this).
  - **Pages for the owner to read are not UI.** An explainer, walkthrough or
    report page in the session artifact folder is exempt even when written, if it
    carries the page marker (`<meta name="review-page">`, `<meta name="explainer">`,
    or the shared stylesheet inlined as `<style data-review-shared>`) or its name
    matches `*explainer*.html`, `*walkthrough*.html`, `*report*.html` or a
    `ship.json` → `ui.explainers` glob. `bin/review-page build` and
    `explainer/render-explainer.mjs` write the marker. A `write` is judged by the
    new text, an `edit` by the page on disk, a `cp` by its source. The marker
    never exempts a file under `ui.globs`: product UI always needs its references.
- **Nested subagents (W1):** `task`, `Task`, `subagent`, `Agent` and similar tools.
- **Merges (W5, C4):** `gh pr merge`, `ao pr merge`, the merge API, a push to `main`/`master`.
- **Unpinned force pushes (C3):** `--force`, `-f`, `+refspec`, `--force-with-lease`
  without `=<branch>:<sha>`.

The orchestrator's bash policy also refuses `ao spawn --mode tui` (O6). Bash is
read as shell words, so a script that writes the file itself is not caught; the
gate stops the plain path. `bash_job` is never blocked.

`references.mjs` holds the references schema and the UI globs for both the
worker gate and `ui-references.mjs` (run as `bin/ui-references`), the PR-side check: a change touching
`ui.globs` fails unless it commits a `references.json` under `ui.research`
(default `docs/research/ui/<topic>/`) and the PR description cites each url.
Tests: `worker-gate.test.mjs`, `ui-references.test.mjs`. `ao/owner-rules.md`
names them per rule.

## Verified interception boundary

Checked against the installed AO Pi v2 distribution, using its
[extension docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md)
and [codemode docs](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/codemode.md),
and the installed implementation:

- `dist/extensions/codemode/execute.js`: sandbox tools call
  `ctx.executeTool(tool.name, args, ...)`.
- `dist/core/agent-session.js`: `_executeNestedToolCall` invokes `runToolCall`
  with `beforeToolCall: ... _beforeToolCall(..., parentId)`; `_beforeToolCall`
  emits `tool_call` with `parentToolCallId` and the same `args` object the tool
  then executes (so git hardening applies). A blocked result becomes an error
  result, and `execute.js` `toScriptValue` throws its text into the script.
  **Codemode cannot bypass this guard to reach bash.** QuickJS itself has no
  Node, filesystem or process APIs.
- Names: the sandbox maps `tools.<identifier>` to the registered tool name
  before calling `ctx.executeTool`, so the guard sees `mcp__dev-radius__search`,
  never an alias, and matches exact names. `codemode` is `model-only` and
  `getCodemodeCallableTools` drops it, so `tools.codemode` does not exist; the
  guard blocks a nested `codemode` anyway. `ALL_TOOLS`, `searchTools` and
  `describeTool` list the callable tools (`_getCallableTools`: active direct
  tools plus every `codemode`/`deferred` tool), so for the orchestrator they show
  `bash, find, grep, ls, read`, plus any MCP/deferred tools, which the guard blocks.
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

Tests: `policy.test.mjs` runs every command and tool-call case in `cases.mjs`
(direct and nested). `extension.test.mjs` drives the lifecycle with a fake Pi API.
`e2e.test.mjs` loads `extension.ts` through Pi's own extension loader into a
real `AgentSession` built like pi-acp's, scripts a faux model to call
`codemode`, and runs each `script` case in the real QuickJS sandbox (blocked
writes leave no file, a blocked `git` repository fsmonitor never runs). It skips
when AO's Pi is not installed (CI). Live runs with a real model, in both
the Pi CLI and the pi-acp construction, are recorded in the review page.

## A running command never holds a worker

Without this, Pi's `bash` returns only when the command exits, and Pi hands
queued messages to the model only after the running tool calls end. A worker in
`sleep 300` read an `ao send` 4 min 21 s late (live repro, software-factory-37).
Inside codemode the whole script is one tool call, and scripts have no timers.
See `docs/research/research-261112-pi-tool-call-blocks-steer.md`.

For workers (`background.mjs`, `jobs.mjs`, `inbox.mjs`, `repair.mjs`):

- **`bash`** is Pi's bash with two extra parameters. Each command runs as a job
  in its own process group, with its output in a log file. A short command
  returns as before: output, exit code, `timeout` kills. `background: true`
  returns a job id at once. A command still running after `yield_after` seconds
  (default 120) keeps running in the background, and the result gives its job id
  and log. With `timeout` at or under `yield_after`, the command is killed at the
  timeout as before.
- **A message moves the command to the background at once.** While a command
  runs, the tool checks Pi's queue (a steer: Pi's own UI, or `ao send --steer`
  through AO patch 0002, seen on Pi's `input` event) and AO's queue (a plain `ao
  send`, or any message while 0002 is not installed). AO is read with one local
  `ao session get <id> --transcript 40 --json` at most once per second, and only
  while a command runs: no GitHub call. The result shows the message, so the
  model reads it in the same turn. In a codemode script, `tools.bash` resolves
  with `{ job, background: true }`; later calls in that script are refused
  until the turn ends, so the script stops and the model reads the message. AO
  still delivers its queued turn after the turn ends, and the model is told not
  to redo the work.
- **Commands that only wait never run in the foreground** (`foreground.mjs`).
  A command that sleeps more than 20 s in total (`sleep 295; tail -2
  /tmp/ship-636b.log`, any chain with `;`, `&&`, `||` or newlines), a
  `while`/`until` poll, a `for` loop that sleeps, `watch`, `wait` or `tail -f`
  starts as a background job at once. The result is an error naming the
  reason, the job id and log path, and tells the model to poll with `bash_job
  wait`. Quoted text is not read as a command. A bare `sleep` under the limit
  runs, and with a message queued every command yields at 20 s instead of 120 s.
  This is a check in code: a prompt rule did not stop hackathon-120 from holding
  itself 295 s at a time.
- **`bash_job`**: `status` (all jobs, or one), `output` (new output since the last
  read), `wait` (at most 120 s; returns early when the job ends or a message
  arrives: the timer-free way for a script to poll), `kill` (TERM to the process
  group, KILL after 1.5 s).
- **Restarts.** Each job is recorded next to its log, in
  `$TMPDIR/ao-pi-jobs/<Pi session id>/` (or `AO_PI_JOBS_DIR`). `session_shutdown`
  (quit, reload, new session) kills the session's jobs. `session_start` adopts a
  job only if its pid still has the start time recorded for it; any other record
  is marked lost, and that pid is never signalled. A daemon kill skips
  `session_shutdown`, so its jobs keep running until the restarted session
  adopts them, and its `session_shutdown` kills them.
- **Orphan tool calls.** A session killed during a tool call keeps the call with
  no result, and Anthropic rejects every later request (`tool_use ids were found
  without tool_result blocks`, software-factory-31 after the 08:53 restart). Pi's
  own providers add a placeholder; the `claude-code` provider does not. A
  `context` hook adds an error result (`Interrupted: the session stopped...`,
  naming the job if it still runs) right after the call, before every request.
  It changes only the request, not the session file. It skips calls that have a
  result anywhere, and calls in errored or aborted messages, which providers
  drop. Applied twice, it changes nothing.

**Orchestrator:** none of this. `bash` runs Pi's own bash unchanged, after the
single-command guard; `background` and `yield_after` are refused, and so is
`bash_job`, both directly and nested. The orphan repair applies to every role.

The extension has no reach into AO's own queue: when a steer is refused
(`CHAT_STEER_UNSUPPORTED`, without patch 0002), the message still becomes a
queued AO turn, and the next queue check finds it.

## A message from another session never takes the owner's draft with it

In a terminal (TUI) session Orchestrator types another session's `ao send` into
the prompt as an `<ao-session-delivery ...>...</ao-session-delivery>` block. Its
draft guard needs a terminal surface inspector, which pi's adapter lacks, so the
block can land in the middle of what the owner is typing and both go out as one
prompt. The `input` hook (`delivery-split.mjs`) sends only the delivery blocks,
all of them in order, and puts the owner's own text back in the editor with
`ctx.ui.setEditorText`, spacing as typed: where line breaks touch the block on
both sides the longer run is kept, and line breaks between a block and the start
or end of the draft (the delivery's own) are dropped. A delivery alone, or input
with no delivery, passes through unchanged. It runs only on typed input
(`source` `interactive`) when `ctx.mode` is `tui`: in RPC (chat) hosts a delivery
is its own prompt and there is no editor to restore into.
`delivery-split.test.mjs` has one test per rule; `delivery.e2e.test.mjs` checks it
in a real Pi session bound as TUI and as RPC.

## Pictures in a terminal reply open in one tap

In a terminal (`tui`) session in Orchestrator, a reply that holds ```` ```mermaid ````
fences or names picture files that exist (`![alt](shot.png)`, or a bare path such as
`shots/panel.png`) becomes one page when the run settles (`agent_before_settle`,
`visuals.mjs`):

- `review/markdown-page.mjs` builds it from the reply: each diagram (flowchart,
  `stateDiagram-v2`, ...) zooms with the wheel, pans with a drag and fits again on a
  double-click; each picture opens full size on a tap; the reader's light or dark theme.
- It is saved under `$AO_DATA_DIR/artifacts/$AO_SESSION_ID/visuals/`, registered with
  `ao artifact add` and opened with `ao preview`.
- The reply gets one line, `Visuals (2 diagrams, 1 picture): ao://sessions/<project>/<session>/artifacts/visuals/<page>.html`.
  A standalone session (empty project ID) has no session link, so the line names the
  page's path and says it was saved as an artifact and opened.

Why: `ao render` refuses terminal sessions (`SESSION_MODE_MISMATCH`) and `ao preview`
of a `.md` file shows Mermaid fences as code. Chat (pi-acp) sessions, runs that
failed or were stopped, sessions outside Orchestrator and replies without pictures get
nothing. A failed `ao` command is named under the link.

## Checks and rollback

From this directory: `npm ci --ignore-scripts --legacy-peer-deps` then
`node --test *.test.mjs` (Node 22.18+ for native TypeScript stripping; CI uses 26).
`ship.json` runs the same checks. `cases.mjs` is the executed allow/deny table used
by the visual review page. There is one runtime dependency, pinned with a lockfile.

`background.test.mjs` covers orphan repair, the job registry (process groups,
adopt or ignore after a restart) and the inbox (rate limit, one interruption per
message). `background.e2e.test.mjs` runs the owner's repro in a real Pi session:
the model runs `sleep 300`, a steer comes 1 s later, and the model reads it in the
same turn (0.04 to 0.11 s after it was sent; the turn ends after about 1 s, not
300 s). It also covers a plain AO-queued message, a codemode script, auto-yield
with `bash_job wait`, an explicit timeout, the orchestrator refusals, a restored
transcript with an orphan, and that no job outlives its session.

Rollback of the background jobs only: revert that commit. Pi's own bash returns,
and jobs still running are left alone (kill them from `$TMPDIR/ao-pi-jobs`).

Rollback of the codemode change only: revert this PR's commit. The previous
loadout (orchestrator without codemode, worker codemode a no-op under pi-acp)
returns on the next session start or `/reload`. To keep the extension but drop
orchestrator codemode, remove `'codemode'` from `ORCHESTRATOR_TOOLS` in
`policy.mjs`: the outer call is then blocked again.

Rollback of orchestrator merges only: revert the commit that added
`checkAoMerge`/`checkGhMerge` in `policy.mjs`. `gh pr merge` is then blocked
again and `ao pr merge` falls back to the broad `ao …` rule; to block it too,
make `checkAoMerge` always `fail(...)`. Takes effect on `/reload` or a new
orchestrator session.

Full rollback: remove this package entry from `~/.pi/agent/settings.json` → `packages`
and reload/restart Pi. Clear only the software-factory project's
`orchestratorRulesFile` and `agentRulesFile` fields (empty file flags), preserving
other configuration. Rule files are loaded from the spawned checkout: until this
PR is available there, the configured paths may be absent. Do not merge to enable
them without the owner's separate approval.
