# Pi sessions and the Chat default: why some started in Terminal

Date: 2026-11-11 (Asia/Saigon). Source read: `OrchestratorInc/agent-orchestrator` at tag `v0.14.11-nightly.202611100625` (commit `5c65e80`). Installed: `ao 0.14.11-nightly.202611102030`, Pi `1.5.2`, pi-acp `0.17.1+ao.pi1.5.2` (bundles pi-coding-agent `1.5.2`).

## Answer

No AO patch is needed. AO already defaults Pi orchestrators and workers to Chat. A Pi session lands in Terminal for one of two reasons:

1. **The spawn asked for Terminal.** Every Pi orchestrator recorded as `tui` in `software-factory` (`-3`, `-4`) was spawned with an explicit `ao spawn ... --kind orchestrator --mode tui`. The Pi transcript of the session that ran those commands shows this.
2. **The session's permission mode was not `bypass-permissions`.** Pi's Chat driver declares no approval channel. AO allows Pi Chat only with `bypass-permissions`. When Chat comes from a default rather than an explicit request, AO logs a warning and falls back to Terminal silently. `software-factory-1`, `nestle-vn-1`, `software-factory-2` and the standalone Terminal sessions all ran with `auto`. `nestle-vn-1` and `nestle-vn-2` were also created before pi-acp was installed (pi-acp installed 2026-11-10 18:17 +0700, sessions created at 17:37 and 17:55), which takes the same fallback path.

The `software-factory` and `nestle-vn` projects already set `permissions: bypass-permissions` for worker, orchestrator and reviewer. The global `app_settings.default_session_mode` is `chat`. For those projects, `ao spawn` without `--mode` now gives Chat.

## Code path

`backend/internal/session_manager/manager.go` (spawn), roughly lines 1077–1120:

- `resolveSessionMode` → `startSessionMode` (`chat_spawn.go`). Precedence: explicit `--mode`, then **Chat for every orchestrator**, then `app_settings.default_session_mode`, then `tui`. The contract `contracts/session-start-interface.json` pins `{kind: orchestrator, requested: "", default: "tui"} → chat`.
- Then `m.chat.PreflightChat(harness, permissions)`. For Pi, `capabilityAdmissionError` reports `ChatCapabilityApprovals` missing unless permissions are `bypass-permissions` (`ports.MissingCapabilitiesForPermissions`). The piacp driver sets `ChatCapabilityApprovals: false` on purpose, because pi-acp never sends ACP permission requests.
- With an explicit `--mode chat`, the spawn fails with `SESSION_MODE_UNSUPPORTED`. With an inherited default, the error unwraps to `ErrChatUnsupported`, which is in the fallback list: `"spawn: default Chat unavailable; falling back to TUI"`.
- `applySpawnAgentConfig` fills empty permissions with `auto`. A project with no `permissions` in its config, or a standalone spawn, therefore gets Terminal for Pi.

`ao spawn --mode` help text: "Omitted uses the daemon default". The CLI sends an empty mode. The CLI is not the cause.

## Per-project or per-role mode

There is no per-project or per-role interface setting. `agentConfig.mode` is the agent-owned model or mode list (Amp style); its value is not the UI interface. The only per-session controls are `--mode` and the global `default_session_mode`. For Pi, a project controls the interface through `permissions`:

| Project config | `ao spawn` without `--mode` (Pi) |
|---|---|
| `worker/orchestrator.agentConfig.permissions = bypass-permissions` | Chat |
| no permissions (falls back to `auto`) | Terminal (silent fallback) |
| any, with `--mode tui` | Terminal |
| `auto`, with `--mode chat` | refused: `pi lacks [approvals]` |

Live probe on 2026-11-11, spawned without `--mode` and then killed:

| Session | Spawn | Result |
|---|---|---|
| `software-factory-12` | `ao spawn --project software-factory` | `chat`, `bypass-permissions` |
| `standalone-13` | `ao spawn --standalone --agent pi` | `tui`, `auto` |
| (refused) | `ao spawn --standalone --agent pi --mode chat` | `SESSION_MODE_UNSUPPORTED: pi lacks [approvals]` |

## Why not make the Terminal → Chat switch work for Pi

The switch error is `INTERFACE_HANDOFF_UNSUPPORTED: pi has not declared compatible TUI and Chat identities`. It comes from `interface_transition.go`: the Pi agent adapter does not implement `ports.AgentInterfaceHandoff`. Upstream locks this in with `chatdriver/piacp/handoff_test.go` (`TestPiRemainsChatOnlyWithoutInterfaceHandoff`).

A patch to support it is larger and riskier than the problem:

- The two interfaces store transcripts in different roots. Terminal Pi wrote `~/.ao/data/pi/sessions/<time>_<id>.jsonl` (`software-factory-4`). Chat Pi writes `~/.pi/agent/sessions/--<cwd>--/<time>_<id>.jsonl` (`software-factory-5`). A switch would need `AgentInterfaceHandoff`, a history probe and a storage bridge (`AgentInterfaceHandoffStorageBridge`) that moves files between roots. AO would then carry that patch forward on every nightly.
- The version gap given as a concern is gone: Terminal Pi and pi-acp's bundled Pi are both `1.5.2` now. That still does not prove that pi-acp `session/load` replays a Terminal-written transcript correctly, which includes tool calls and AO's `--append-system-prompt`.
- Starting in Chat avoids the switch entirely and needs no code.

If a switch is still wanted later, the smallest correct patch implements `NativeConversationID` on `adapters/agent/pi` and a storage bridge that copies the JSONL into the target root. Its test replaces `TestPiRemainsChatOnlyWithoutInterfaceHandoff`.

## Steps for the orchestrator after ship (outside this repo)

1. Do not pass `--mode tui` when spawning Pi orchestrators or workers. Omit `--mode`, or pass `--mode chat`.
2. Keep `permissions: bypass-permissions` in `worker`, `orchestrator` and `reviewers` for every project that uses Pi. `software-factory` and `nestle-vn` already have it. A new Pi project needs it before its first spawn. Use `ao project set-config` and preserve every other field.
3. Standalone Pi spawns (`ao spawn --standalone --agent pi`) have no project config, so they always get `auto` and Terminal. Use a project for Pi work, or pass `--mode chat` and expect a refusal until AO adds a permissions flag to `ao spawn`.
4. Existing Terminal sessions cannot be switched. Replace them: kill each one and spawn again without `--mode`. `nestle-vn-1` (orchestrator) and `nestle-vn-2` are still Terminal.
