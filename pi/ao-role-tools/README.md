# AO role tools for Pi

An opt-in Pi package. Nothing here installs it or changes personal Pi settings.
The owner can load this directory as a package when ready for live verification.
Use an absolute local path in `~/.pi/agent/settings.json` → `packages`; relative
paths resolve from the settings file, not the shell's working directory.
Pi loads the package from that path on every session start: a change takes
effect when the checkout at that path has it (pull, then `/reload` or a new
session). Run `npm ci --ignore-scripts --legacy-peer-deps` there once;
`@earendil-works/pi-coding-agent` is supplied by the host Pi, not installed.

## Owner rule: the orchestrator delegates and keeps status (2026-11-12)

> The orchestrator must act like a Claude Code Project. Its context stays clean. It only delegates work and keeps worker status
> up to date. It never investigates, reads logs, greps files, explains, or dumps data into its own context. Enforce this by code,
> not prose.

Each part is a hook in this package, with its test:

| Part | Hook | Code | Test |
| --- | --- | --- | --- |
| One tool: bash, one allowlisted command per call | `session_start` (`setActiveTools(['bash'])`), `tool_call` | `policy.mjs` | `policy.test.mjs`, `e2e.test.mjs` |
| One short status call | bash runs `orchestrator-status` | `../../bin/loop orchestrator-status` | `../../tests/test_orchestrator_status.py` |
| Any command output cut at 2500 characters | `tool_result` | `policy.mjs` `capToolOutput` | `policy.test.mjs`, `extension.test.mjs` |
| Replies: status lines and links, 600 characters | `message_start`, `message_update`, `message_end`, `turn_end` | `reply.mjs` | `reply.test.mjs`, `e2e.test.mjs` |
| Worker reports: one line each with the session link | `input`, `context` | `report-digest.mjs` | `report-digest.test.mjs`, `e2e.test.mjs` |

Workers keep everything they had: codemode, the background bash, the worker gate. None of the hooks above runs for a worker.

## Behavior

At `session_start`, no `AO_SESSION_ID` means no changes. Otherwise the extension
executes `ao session get <id> --json` without a shell (10-second timeout), reads
`session.kind` from the CLI envelope (or `kind` from a direct record), and:

- **Worker:** adds `codemode`, preserving the active tools. When the host did not
  register codemode (AO's pi-acp builds sessions with `createAgentSession` and no
  built-in extensions), the extension registers Pi's own `createCodemodeExtension()`
  first. If that fails it warns and leaves the tools as they are.
- **Orchestrator:** selects only `bash`. A `tool_call` guard refuses every other
  tool by exact name, even if another extension activates it later (`read`, `grep`,
  `find`, `ls`, `codemode`, `edit`, `write`, `bash_job`, MCP tools, `tool_search`,
  aliases such as `Bash`), and any call with a `parentToolCallId`. Codemode is not
  registered for the orchestrator, so no script can reach bash either.
- **Orchestrator checkout, lookup failed:** a session whose working directory is
  `$AO_DATA_DIR/worktrees/<project>/orchestrator[/…]` is restricted as an
  orchestrator even when the AO lookup fails.
- **Lookup error elsewhere, bad JSON or unknown role:** leaves the loadout unchanged
  and notifies the user. `/reload` retries the lookup.

### The orchestrator's bash

Bash runs one command, optionally with one trailing `2>&1`:

| Command | Allowed forms |
| --- | --- |
| `orchestrator-status` | `[--project <id>]... [--hours <n>]`, the status view below |
| `factory-status` | `[--project <id>]... [--hours <n>]`; not `--json` (every row into context). Refused until software-factory has `bin/loop factory-status` (PR 111) |
| `ao spawn`, `ao send`, `ao status`, `ao report` | any arguments, except `ao spawn --mode tui` (O7) |
| `session-archive` | `[--apply] [--json] <session id>...`, the only way to retire a worker (O9): it refuses an active session and saves unsaved work to `rescue/<id>-<topic>` first |
| `ao session` | `ls`, `list`, `get`, `restore` (not `kill`, O9); not `--transcript`, `--before`, `--cap` (reading a worker's conversation) |
| `ao review` | `ls`, `trigger`, `cancel` |
| `ao project` | `ls`, `list`, `get` |
| `ao pr merge` | only `ao pr merge <N> --url https://github.com/<owner>/<repo>/pull/<N> --expected-head-sha <40 hex>` (O8) |

Everything else is refused with the allowed list and "Delegate it: start a worker with ao spawn, or hand it to a running worker
with ao send": `read`, `cat`, `head`, `tail`, `grep`, `rg`, `find`, `ls`, `pwd`, `git`, `gh` (the pinned `gh pr merge` included),
`python`, `node`, `jq`, `sqlite3`, `curl`, wrappers (`bash -c`, `env`, `command`, paths, `VAR=x`), pipes, chaining, redirection,
expansion and globs; `ao browser`, `preview`, `render`, `artifact`, `cue`, `doctor`, `stop`, `start`, `automation`, `agent`,
`orchestrator`, `session history|top|rename|claim-pr|cleanup|delete`, `project add|set-config|rm`, `review submit`. Help flags are
not an exception. The bare names `orchestrator-status`, `factory-status` and `session-archive` run software-factory's own copies beside this package
(`../../bin/`), whatever the PATH. Every result is cut at 2500 characters (`tool_result`), so even an allowed command such as
`ao session ls --json` cannot fill the context.

`shell-quote` tokenizes words after a quote-aware lexical pass. Single/double quoted multiline prompts and literal escaped
operators pass. `$()` and backticks inside double quotes still execute in bash, so they are denied; inside single quotes they are
literal.

### orchestrator-status

`bin/loop orchestrator-status [--project ID] [--hours H]` prints, per project, one line per live worker and one line per open PR:

```
orchestrator-status 2026-11-12T09:06:08Z factory-status fetched_at 2026-11-12T09:07:05Z
hackathon
  W hackathon-144 working/active "#638 Base prompt minimal and domain-agn…" PR #643@bac4141 report 2h checkpoint
  PR #643 DRAFT bac41412ac9178b37922e7ba2d175813d3a9fdfb UNSTABLE FAILURE fetched 54s
  +16 lines cut (orchestrator-status --project hackathon)
```

PR lines come from `bin/loop factory-status --json --hours 0` (REST through ghcache, its quota floor, STALE after 120 s); worker lines
from one `ao session ls --json`; each worker's last report age and state from AO's `ao.db`, opened read-only. Active workers come
first; idle ones are listed only when they acted in the last H hours (default 24) and counted otherwise. At most 8 worker and 8 PR
lines per project, 160 characters per line, 2400 in all with every project keeping its name and at least one line. Exit 3 when any
line is STALE or factory-status could not answer, 2 when AO cannot be read.

### Replies: status lines and links (O5)

Research (Pi v2 docs `extensions.md`, the installed `dist/core/agent-session.js` and `extensions/runner.js`, and pi-acp 0.17.1
`dist/daemon-*.mjs`, 2026-11-12):

- pi-acp forwards each `text_delta` to AO as it streams (`handleMessageUpdate` → `agent_message_chunk`). The owner sees text before
  `message_end`, so `message_end` alone cannot stop a long reply from reaching the owner; it can only change what is stored.
- Pi runs extension `message_update` handlers before its own subscribers (`_emitExtensionEvent`, then `_emit`), and hands them the
  same `assistantMessageEvent` object. A handler that rewrites `delta` changes what pi-acp sends. This is the hook that can enforce
  the cap on the owner's screen.
- `message_end` may return a replacement message with the same role; Pi replaces the stored message in place, so the long text
  never enters the orchestrator's context.
- `turn_end` may append a hidden `custom_message` and `continue: true` for one more model request in the same run.

So `reply.mjs` does all three. Text past the cap (`AO_ORCHESTRATOR_REPLY_LIMIT`, default 600), and from the first explanation
section on (a Markdown heading, or a line that is only a bold label such as `**Root cause:**`), is never sent; one marker is sent
instead: `[Reply cut: …. Long explanations go to a worker that builds a page.]`. A table is cut once it passes
`AO_ORCHESTRATOR_TABLE_ROWS` lines (default 6). The stored reply keeps what the owner saw plus the marker. The model then gets a
hidden instruction: reply again in 600 characters, or start a worker for a review page and reply with its `ao://sessions` link. At
most two retries per run.

What no hook can do: un-send text. A bold label (`**Why it failed**`) is only known to be a label when its line ends, so the start
of that one line (at most 80 characters) can reach the owner before the marker; a heading is caught at `## X`. A table is only
known to be too long when its 7th line ends, so its first 6 lines have been streamed by then. The stored reply drops both.
Holding text back until its line ends would avoid this, but pi-acp forwards only `text_delta` events, so a held last line would
never reach the owner. The cap counts characters of text blocks only; thinking and tool calls pass as they
are. The check is lexical: a 600-character explanation without headings or tables passes. The Pi CLI's own TUI reads the same
events, so it shows the same cut text as AO.

### Worker reports: one line each (O6)

AO cannot deliver reports as summaries (checked 2026-11-12): `ao report` stores a note of up to 1000 characters (`reports.note`
CHECK in `ao.db`), the report coordinator puts each batch into the orchestrator's next prompt as
`<ao-worker-reports>\nReports since your previous turn:\n\n[state] [title](ao://sessions/<project>/<session>)\n<note>\n<outputs>`,
and no `ao project set-config` field, `ao report` flag or `ao send` flag asks for a summary. So the trim is in Pi:
`report-digest.mjs` rewrites that block in the `input` hook (`action: 'transform'`) into
`[state] <title> ao://sessions/<project>/<session>: <first sentence, at most 160 characters> <PR and artifact links>`, and a
`[from <session>]` message to 300 characters with its session link. The `context` hook applies the same to prompts already in the
history (a restored session). The owner's own words in the prompt are never changed. The full report stays in AO, one click away.

### Worker gate (owner rules)

`worker-gate.mjs` is the worker's `tool_call` guard; `role-tools.ts` calls it for
every worker tool call, nested codemode calls included. It refuses:

- **UI before research (O2, W7).** Writing a UI file: a `write`/`edit`, a bash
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
    `ship.json` → `ui.explainers` glob. `bin/ship review-page build` and
    `explainer/render-explainer.mjs` write the marker. A `write` is judged by the
    new text, an `edit` by the page on disk, a `cp` by its source. The marker
    never exempts a file under `ui.globs`: product UI always needs its references.
- **Nested subagents (W1):** `task`, `Task`, `subagent`, `Agent` and similar tools.
- **Merges (W5, C4):** `gh pr merge`, `ao pr merge`, the merge API, a push to `main`/`master`.
- **Unpinned force pushes (C3):** `--force`, `-f`, `+refspec`, `--force-with-lease`
  without `=<branch>:<sha>`.

The orchestrator's bash policy also refuses `ao spawn --mode tui` (O7). Bash is
read as shell words, so a script that writes the file itself is not caught; the
gate stops the plain path. `bash_job` is never blocked for a worker.

`references.mjs` holds the references schema and the UI globs for both the
worker gate and `ui-references.mjs` (run as `bin/ship ui-references`), the PR-side check: a change touching
`ui.globs` fails unless it commits a `references.json` under `ui.research`
(default `docs/research/ui/<topic>/`) and the PR description cites each url.
Tests: `worker-gate.test.mjs`, `ui-references.test.mjs`. `ao/owner-rules.md`
names them per rule.

### A running command never holds a worker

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

From this directory: `npm ci --ignore-scripts --legacy-peer-deps` then `node --test *.test.mjs` (Node 22.18+ for native
TypeScript stripping; CI uses 26). `ship.json` runs the same checks, and `python3 -m unittest tests.test_orchestrator_status` for
the status view. `cases.mjs` is the executed allow/deny table. `e2e.test.mjs` and `background.e2e.test.mjs` load `extension.ts`
through Pi's own loader into a real `AgentSession` built like pi-acp's; they skip when AO's Pi is not installed (CI).

`background.test.mjs` covers orphan repair, the job registry and the inbox; `background.e2e.test.mjs` runs the owner's `sleep 300`
repro and the orchestrator refusals.

**Rollback of the delegate-only orchestrator (this change).** Pi loads this package from the path in `~/.pi/agent/settings.json`
→ `packages` (today `/Users/vietthangvunguyen/Workspace/software-factory/pi/ao-role-tools`). Point that entry back at a checkout
of the commit before this change, for example
`git -C ~/Workspace/software-factory worktree add ~/Workspace/software-factory-worktrees/role-tools-before <sha before the merge>`
and use `~/Workspace/software-factory-worktrees/role-tools-before/pi/ao-role-tools`, then `/reload` or start a new orchestrator
session. The orchestrator gets back read, grep, find, ls, codemode, gh, git and the pinned gh merge (#73, #105); workers are
unchanged either way. Or `git revert` the merge commit on main, which does the same for every checkout at that path. Each part can
also be turned off alone: remove its `pi.on(...)` lines in `role-tools.ts` (`message_*`/`turn_end` for the reply cap,
`input`/`context` for the report digest, `tool_result` for the output cut).

Rollback of the background jobs only: revert that commit. Pi's own bash returns, and jobs still running are left alone (kill them
from `$TMPDIR/ao-pi-jobs`).

Full rollback: remove this package entry from `~/.pi/agent/settings.json` → `packages` and reload/restart Pi. Clear only the
software-factory project's `orchestratorRulesFile` and `agentRulesFile` fields, preserving other configuration.
