# Pi Chat sessions cannot be steered: cause and patch 0002

Date: 2026-11-12 (Asia/Saigon). Source read: `OrchestratorInc/agent-orchestrator` at tag `v0.14.11-nightly.202611102030` (commit `999321b`). The app updated itself to `v0.14.11-nightly.202611111028` (commit `4511197`) during the work; the patch applies to both, and `bin/ao-patch rebase` and `build` pass on the newer one, so `upstream.lock` names it. Installed: Pi `1.5.2`, pi-acp `0.17.1+ao.pi1.5.2` (`~/.local/lib/ao-pi-acp/0.17.1-pi1.5.2`, which loads Pi 1.5.2 from `~/.ao/data/harnesses/pi/versions/v2`), `@agentclientprotocol/sdk` `0.22.1`, Bun `1.3.14`.

## Answer

The gap is in pi-acp, but AO can close it on its side, and patch `ao-patches/patches/0002-Let-Pi-Chat-take-steering-into-a-running-turn.patch` does that. Pi itself can take guidance during a run. pi-acp, the ACP adapter AO uses for Pi Chat, exposes no way to reach that ability. AO's generic ACP driver already steers through an ACP extension, so the patch teaches pi-acp that extension from AO's Pi driver.

## How AO steers a Chat turn

- `service/chat/steer.go`: `Controller.steerer()` uses a driver only when the conversation negotiated `ChatCapabilitySteer`. If it did not, `Steer` fails with `ErrSteerUnsupported` (HTTP `CHAT_STEER_UNSUPPORTED`). `PromoteQueuedTurn` fails the same way, and `SteerOrSend` (`ao send --steer`) falls through to a normal send.
- `adapters/chatdriver/acp/driver.go` `conversationCapabilities`: an ACP conversation gets `steer` only if `initialize` returns `_meta.steering.supported: true`.
- `adapters/chatdriver/acp/steer.go`: the steer itself is the ACP extension request `_session/steering` with `{sessionId, prompt, _meta.steering.idleBehavior: "promptRequired"}`. The expected answer is `{outcome: "injected" | "promptRequired"}`, and `-32601` counts as a definite refusal.
- When there is no steer, messages sent during a turn stay queued. When the turn ends, `queuedBatchInput` (`service/chat/batch.go`) sends them to the provider as one new prompt: "Orchestrator pending messages in enqueue order … kind steer identifies active-turn guidance". So "kind steer" items reach Pi only after the turn they were meant for has ended.

## Why Pi never negotiates it

- pi-acp's `initialize` (`dist/daemon-*.mjs`, `PiAcpAgent.initialize`) returns `agentCapabilities` with no `_meta`. AO therefore never turns steer on for Pi.
- pi-acp's `extMethod` dispatcher knows only `pi-acp/ping` and `pi-acp/runtime-info`. Any other method throws `RequestError.methodNotFound`. `_session/steering` gets `-32601`.
- While a turn is running, pi-acp's `session/prompt` queues the new prompt in `PiAcpSession.pendingMessages` and runs it after `agent_settled`. That is a follow-up, not a steer.
- `/steering` and `/follow-up` in pi-acp only set Pi's delivery modes. They do not deliver anything.
- The pi-acp npm package has no newer release than 0.17.1 (2026-05-19).

Pi itself supports it. `AgentSession.steer(text, images)` (Pi 1.5.2, `dist/core/agent-session.js`) queues a message that enters after the current assistant message and its tool calls, before the next model call. `docs/sdk.md` (Prompting) and the RPC `steer`/`follow_up` commands (`docs/rpc.md`) document this. A prompt sent while Pi is streaming must choose `steer` or `followUp`.

Live data agrees. `~/.ao/data/ao.db` has 0 rows in `conversation_steer_deliveries`, and Pi Chat sessions have 60 batched turns (57 without a delivery kind, 3 `drain`) and no steered ones.

## Before and after, measured

Both runs use AO's real ACP driver (`acp.New` → `Start` → `SendTurn` → `Steer`), the installed pi-acp and Pi, and a local fake OpenAI-compatible model. The model's first step runs `sleep 3; echo done` with bash, then it replies with the user messages it saw. The steer goes out 1.2 s into the turn.

| | upstream | with 0002 |
|---|---|---|
| `steer` capability after `initialize` | false | true |
| `_session/steering` during the turn | `-32601 Method not found` (definite refusal) | `injected`, landed on the running turn id |
| What the model saw in that turn | `["Run the check."]` | `["Run the check.", "Owner: use the staging database instead."]` |
| Turn | completed, guidance absent | completed, guidance read before its next model call |

## The patch

`backend/internal/adapters/chatdriver/piacp/steering_preload.mjs`, embedded in the Pi driver, is written next to the existing models preload. Pi's driver starts pi-acp with `BUN_OPTIONS=--preload=<steering> --preload=<models>`. The steering preload must come first because the models preload clears `AO_PI_ACP_ENTRY` in the daemon. In the pi-acp daemon only, a Bun loader plugin hooks the agent that `@agentclientprotocol/sdk`'s `AgentSideConnection` builds:

- `initialize` adds `_meta.steering.supported: true`.
- `_session/steering` returns `injected` when the session has a running prompt and Pi is streaming, after calling `piSession.steer(text, images)`. The ACP blocks are converted the same way pi-acp converts `session/prompt`.
- With no run, or a session this connection does not hold, it returns `promptRequired`, and AO sends the guidance as a normal turn.
- If the run settles while Pi is still queuing the steer, the preload takes the steer back out of Pi's queue and returns `promptRequired`. Left there, the steer would ride along with Pi's next prompt after AO had already sent it as a turn of its own, so the model would see it twice.
- Every other extension method goes to pi-acp's own dispatcher.
- If the SDK's constructor line changes, the preload logs one line and leaves pi-acp as it is. Pi then stays unsteerable, as it is today, rather than breaking.

Tests (`go test ./internal/adapters/chatdriver/piacp`):

- `TestLaunchPreloadsTheCurrentModelsIntoPiACP` checks the preload order and that the files are written.
- `TestPiACPWithoutTheSteeringPreloadCannotBeSteered` reproduces the gap on a fake pi-acp (`testdata/steering`).
- `TestSteeringPreloadDeliversGuidanceIntoARunningPiTurn` covers injected, promptRequired, the race, empty input, and passthrough.

The broader `go test ./internal/adapters/chatdriver/... ./internal/service/chat` passes, except for `opencodev2acp`'s `TestWrongOpenCodeMajorIsRejectedBeforeACPProcessLaunch`, which fails the same way on the unpatched tag. It picks up the OpenCode installed on this machine.

## Risks

- The hook relies on one line in `@agentclientprotocol/sdk`'s `dist/acp.js` (`const agent = toAgent(this);`) and on `PiAcpSession`'s `promptRunning`/`piSession` fields. A pi-acp upgrade could move them. The failure mode is today's behaviour, not a crash.
- Withdrawing a stranded steer touches Pi's `_steeringMessages` and `agent.steeringQueue.messages`. If those internals change, the preload reports `injected` and Pi delivers the steer with its next prompt. The text arrives once, but AO attributes it to the turn that had just ended.
- `bin/ao-patch install` replaces only the daemon. This patch is backend only (the preload is embedded in the Go binary), so it reaches the app with the daemon.
