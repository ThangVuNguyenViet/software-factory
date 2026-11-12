# A running Pi tool call holds the worker: cause, repro and fix

Date: 2026-11-12 (Asia/Saigon). Read: Pi `1.5.2` at `~/.ao/data/harnesses/pi/versions/v2` (docs and `dist`), pi-acp `0.17.1+ao.pi1.5.2` (`~/.local/lib/ao-pi-acp/0.17.1-pi1.5.2/dist/daemon-DTmhT4aC.mjs`), pi-claude-code at `d5b5e04` (`~/.pi/agent/git/github.com/earendil-works/pi-claude-code`), AO `v0.14.11-nightly.202611111839` source (`~/.cache/ao-patch/trees/v0.14.11-nightly.202611111839`), installed AO daemon `0.14.11-nightly.202611111839` (upstream; patch 0002 not installed), Claude Code docs at `code.claude.com/docs/en`.

## Answer

Two separate waits stack up. (1) Pi's `bash` returns only when the command exits, and nothing can end it early except an abort. (2) Pi hands queued messages to the model only between tool batches, so a message waits for the running tool. Patch 0002 fixes neither: it gets a steer into Pi's queue, where it still waits for the tool. In codemode, the whole script is one tool call, and scripts have no timers.

The fix is a Pi extension in `pi/ao-role-tools` (stacked on PR #73). Workers get a `bash` that runs each command as a job, moves it to the background after `yield_after` seconds or as soon as a message waits, and a `bash_job` tool to read, wait on and kill jobs. A `context` hook repairs tool calls left without a result by a restart. Nothing needs the AO app reinstalled.

## Repro (live, software-factory-37, a Pi Chat worker)

| Time (UTC) | Event |
|---|---|
| 02:32:55 | bash `date; sleep 300; date` starts |
| 02:33:39 | `ao send` ALPHA-7 → queued as a separate AO turn |
| 02:33:39 | `ao send --steer` → `this agent cannot take guidance while it is working (CHAT_STEER_UNSUPPORTED)` |
| 02:37:55 | sleep ends; the turn ends; the model says "No other message came in while it ran" |
| 02:38:00 | ALPHA-7 runs as its own turn: **4 min 21 s after it was sent** |

This session (software-factory-36) had the same thing happen live: two orchestrator messages (02:33 and 02:48) sat queued behind the running turn.

## Pi's bash tool

`dist/core/tools/bash.js`:

- Schema `{ command, timeout? }`; `timeout` is "optional, no default timeout". No background option.
- `createLocalShellOperations.exec` spawns the shell `detached` (own process group), streams stdout/stderr to `onUpdate` (throttled UI updates only), and awaits `waitForChildProcess`. It returns only on exit, timeout (kills the tree) or abort (`signal` → `killProcessTree`).
- The result carries `structuredContent { output, truncated, full_output_path?, exit_code, wall_time_seconds }`, which codemode scripts receive (`docs/codemode.md`, Call tools).

## When Pi reads a queued message

- `pi-agent-core/dist/agent-loop.js` `runLoop`: the model is called, then `executeToolCalls` awaits every tool, then `finishTurn`, then `getSteeringMessages()`. Steering is read only at that boundary.
- `AgentSession.steer` (`dist/core/agent-session.js`) documents it: "Delivered after the current assistant turn finishes executing its tool calls, before the next LLM call." `docs/extensions.md` (`pi.sendMessage`, `deliverAs: "steer"`) says the same.
- `docs/codemode.md`: a script "runs as the body of an async function in a QuickJS sandbox … no … timers"; "Calls still running when the script ends are cancelled, and unawaited promises are discarded."
- What an extension can see while a tool runs: the `input` event fires with `streamingBehavior: "steer"` when a steer is queued (`docs/extensions.md`, Input Events); `ctx.hasPendingMessages()`. `queue_update` exists (`docs/json.md`) but is not an extension event.

## pi-acp and AO

- pi-acp `PiAcpSession.prompt`: a prompt during a run goes into `pendingMessages` and runs after `agent_settled`. That is a follow-up, not a steer. `cancel()` aborts the whole run.
- pi-acp has no `_session/steering` before patch 0002 (see `research-261112-pi-chat-steering.md`). The installed daemon is upstream, hence `CHAT_STEER_UNSUPPORTED` above.
- AO's ACP client advertises no terminal or fs capability (`backend/internal/adapters/chatdriver/acp/driver.go`, `ClientCapabilities` has only `_meta` extensions). `CreateTerminal` returns `errClientCapability` (`acp/client.go`). So pi-acp's `buildAcpToolOverlay` returns null, Pi's local bash runs, and an extension tool named `bash` replaces it (`docs/extensions.md`, Overriding Built-in Tools).
- AO without steer queues a message as a turn behind the running one (`service/chat/batch.go` per the 0002 research). `ao session get <id> --transcript N --json` lists `turns[].state == "queued"` and the message text; it is a local daemon call (about 0.1 s).

## Claude Code, for comparison

- `run_in_background: true` "start[s] the command as a background task and continue[s] working while it runs"; tasks have IDs, output goes to a file Claude reads (tools-reference, [Background commands](https://code.claude.com/docs/en/tools-reference#background-commands); interactive-mode, [Background Bash commands](https://code.claude.com/docs/en/interactive-mode#background-bash-commands)).
- "When a foreground command reaches its timeout without finishing, Claude Code moves it to the background instead of stopping it, unless the command starts with `sleep`"; the default timeout is two minutes (`BASH_DEFAULT_TIMEOUT_MS`), max ten (tools-reference, [Foreground commands that move to the background](https://code.claude.com/docs/en/tools-reference#foreground-commands-that-move-to-the-background), [Timeout and output limits](https://code.claude.com/docs/en/tools-reference#timeout-and-output-limits)).
- Monitor tool: watches a background command and "Claude interjects when an event arrives" (tools-reference, [Monitor tool](https://code.claude.com/docs/en/tools-reference#monitor-tool)).
- Messages queued while Claude runs tools reach it "as soon as those tool calls finish, within the same turn"; `Ctrl+Enter` moves running shell commands to the background "and Claude reads your messages in the same turn" (interactive-mode, [When Claude Code sends what you queued](https://code.claude.com/docs/en/interactive-mode#when-claude-code-sends-what-you-queued)).

The extension follows the same shape: background on request, auto-background at 120 s, background at once when a message waits, and the message in the same turn.

## The restart orphan

- software-factory-31's Pi session file (`~/.pi/agent/sessions/--Users-vietthangvunguyen-.ao-data-worktrees-software-factory-software-factory-31--/2026-11-11T20-18-58-205Z_01a1cc43-801d-7287-900d-60f8a8d29fe6.jsonl`, read only): entry 80 (21:03:42Z) is an assistant `toolUse` `toolu_0143XNe93Mye9UMMWZAtRGmP` (`bash sleep 600; …`) with no `toolResult`. The daemon restart came during the sleep. Entries 83 to 99 are seven prompts, each answered by `stopReason: error`, "upstream said: messages.66: `tool_use` ids were found without `tool_result` blocks".
- Pi's providers repair this: `pi-ai/dist/api/transform-messages.js` adds `"No result provided"` results for orphaned calls. The session uses `claude-code` (`pi-claude-code`), whose `prepareFrames` (`src/transcript.ts`) maps messages to Anthropic frames without that step, so the orphan reaches the API.
- An extension `context` handler runs before every request inside `transformContext` (`dist/core/sdk.js`; `ExtensionRunner.emitContext`), for every provider, and changes only the request.
- Skip assistants with `stopReason` error/aborted: `transformMessages` drops them, so a result for their calls would be an orphan the other way.

## Layer

| Layer | Fits | Cost |
|---|---|---|
| Pi extension (`pi/ao-role-tools`) | overrides `bash`, adds `bash_job`, sees steers on `input`, can read AO's queue, `context` repairs requests, `session_start/shutdown` for jobs | none: already a configured package; pull and `/reload` |
| pi-acp | could steer on `session/prompt` mid-run | a fork of pi-acp, reinstalled per Pi version |
| AO daemon patch | could repair transcripts or interrupt turns | app daemon swap (`bin/ao-patch install`), cannot change Pi's tool loop |

Chosen: the extension. Patch 0002 still helps: with it `ao send --steer` goes straight into Pi's queue, and the extension sees it with no polling delay. Without it, `--steer` is refused, but the message still becomes a queued AO turn, which the extension reads within a second.

## Measured

`pi/ao-role-tools/background.e2e.test.mjs`, a real Pi `AgentSession` loading the extension through Pi's loader, faux model: `sleep 300`, steer at 1.0 s. The model read the steer 0.04 to 0.11 s later and the turn ended at about 1.1 s (before: about 300 s). Under Bun 1.3.14, the pi-acp runtime: 0.032 s and 1.035 s.

## Risks

- A daemon kill skips `session_shutdown`: jobs keep running until the restarted session adopts them (or until the machine restarts). Adoption needs pid and `ps lstart` to match, so a reused pid is never signalled.
- The AO queue read uses `ao session get --transcript --json`'s current shape (`transcript.turns[].state`, `entries[].turnId/text`). If it changes, the read returns nothing, and only Pi-queue steers interrupt.
- A model that ignores the instruction can still repeat work for the AO turn that arrives after the current one ends.
- The bash override fixes `bash` only. Other long tools (an MCP call) still hold the turn.
