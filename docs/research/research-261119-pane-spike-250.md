# Pane spike: the four unknowns for a Pane-driven run (sf#250, 2026-11-19)

Ticket: https://github.com/ThangVuNguyenViet/software-factory/issues/250 (parent #248). Starting evidence:
`hackathon/plans/reports/pane-factory-capabilities-261118.md`, which was written from docs alone because Pane wasn't running.

Everything here was run against Pane 2.4.240 on the Mac. `runpane doctor --json` first showed `daemon.reachable: false`.
I queued for room with `libexec/capacity wait --max-wait 3600`, but the queue gave up after an hour: 16 live sessions against a
cap of 12, swap at 90%. I then opened Pane anyway (`open -a Pane`) and kept the agent work small: two Pi runs of about 12 s each
on claude-haiku-5-5, and two Claude tabs that never got past their first screen. Everything else used shell commands only. Pane wasn't running before the
spike, so I quit it again afterwards (`osascript -e 'quit app "Pane"'`).

Setup: one Pane Session, `TEST spike 250`, holding two Panes on throwaway fixture repos and the two Panes the profile runs opened.
All four Panes are archived, the Session is archived (`sessions update` with `{"archived":true}`), and the test profiles and fixture
folders are deleted. The two fixture repos are still in Pane's repo list, `pane-spike-250-fixture` (scratchpad) and `pane-spike-250-trusted` (its folder,
`software-factory/.claude/worktrees/pane-spike-250-fixture`, is deleted). runpane has no command to remove a repo, so take them out in the app.

## Summary

| Question | Answer |
| --- | --- |
| 1. Does `panels create --tool-command` with a chosen model pass readiness? | **Pi: yes, end to end.** **Claude: detection yes, but a fresh worktree stops at Claude's folder-trust screen.** |
| 2. Does `notify --resume` get the answer after the caller restarts? | **Not for a caller that dies mid-wait.** When the caller is killed (SIGTERM or SIGKILL), Pane expires the card ("the asker stopped waiting") and `--resume` returns `unavailable`. The CLI never returns `{waiting:true,id}`; only `runpane mcp` does, so a clean "waiting, exit, resume later" path isn't open to a CLI driver and wasn't tested. |
| 3. Can a panel's usage events be joined to it for token cost? | **Claude: yes**, through `resumeId` = `usage_events.agent_session_id` (26 of 26 past Claude tabs join). **Pi: no**, because Pane doesn't index Pi; the cost has to come from Pi's own session file, which `resumeId` names. |
| 4. Can a profile fan out to several tabs? | **No.** A step has exactly one next step for each outcome; a list or a `parallel:` key fails validation and the profile can't launch. You only get parallel work by launching separate runs, and each one opens its own Pane (worktree). |

## 1. `--tool-command` with a chosen model

Commands (Pane `32d73d85` on a fixture repo; the brief tells the agent to write `{"agent":…,"ok":true}` and run
`runpane report --state done --summary-file <that file>`):

```sh
runpane panels create --pane $P --title q1-claude-haiku --agent claude \
  --tool-command "claude --model claude-haiku-5-5 --dangerously-skip-permissions" \
  --initial-input-file brief-claude.md --source agent --no-focus --wait-ready --wait --timeout 5m --yes --json
# exit=1 after 1 s
```

```json
"tool": {"command": "claude --model claude-haiku-5-5 --dangerously-skip-permissions", "agent": "claude"},
"readiness": {"ok": false, "state": {"isCliReady": true, "agentType": "claude", ...},
  "blocked": {"kind": "first-run-dialog", "message": "... claude '--mcp-config=~/.pane/mcp/pane-http.json' --settings '~/.pane/claude-prompts/<h>.json'
     --model claude-haiku-5-5 --dangerously-skip-permissions --session-id b3303c8a-… \"$(cat '<prompt file>')\" ...
     Quick safety check: Is this a project you created or one you trust? ❯ No, exit / Yes, I trust this folder"}}
```

- Pane identifies the agent from the command (`agentDetection: command`). It keeps `--model`, adds its own `--mcp-config`,
  `--settings` and `--session-id <panelId>`, and passes the brief as an argument.
- Every fresh worktree path gets Claude's trust screen. I tried twice:
  - The first fixture was in the scratchpad.
  - The second was under `~/Workspace/software-factory/.claude/worktrees/`, inside a folder Claude already trusts. Trust doesn't
    pass down from a trusted parent folder, so the screen appeared again.
  - I didn't answer the screen, because that is the owner's decision. Both tabs were closed with `panels close --force`.
- With `--wait`, a readiness block returns exit 1 at once. The CLI's documented "blocked" exit is 4, so the driver has to read
  `readiness.blocked` from the output rather than rely on the exit code.

```sh
runpane panels create --pane $P --title q1-pi-haiku --agent pi --tool-command "pi --model anthropic/claude-haiku-5-5" ... --wait
# exit=1: blocked.kind "agent-prompt": "→ Trust / Trust parent folder (...) / Trust (this session only) / Do not trust ..."
#         initialInput.delivered false ("Pane sends it once the prompt is answered")

runpane panels create --pane $P --title q1-pi-noapprove --agent pi \
  --tool-command "pi --no-approve --model anthropic/claude-haiku-5-5" \
  --initial-input-file brief-pi.md --source agent --no-focus --wait-ready --wait --timeout 5m --yes --json
# exit=0 after 12 s
{"ok":true,"outcome":"report","panelId":"a33a2eba-…","report":{"state":"done","summary":"{\"agent\":\"pi\",\"ok\":true}","summaryPath":".../out-pi.json"}}
```

- Pi asks the same trust question. `pi --no-approve` ("Ignore project-local files for this run") skips it without trusting anything,
  and the whole path then works: readiness, brief delivery, the report, and `--wait` exit 0.
- Pi's session file shows `model: claude-haiku-5-5`, so the model given in `--tool-command` was the one used.

What the driver needs:
- **Pi:** add `--no-approve` to every step's command.
- **Claude:** the folder trust has to be settled before the tab opens. One way is to give each new Pane worktree path the trust flag
  in `~/.claude.json` (`projects[<path>].hasTrustDialogAccepted`); another is for the owner to accept the screen once per Pane.
  That is a setting change, so it is the owner's call. Until then, Claude steps under Pane can't start without someone at the screen.

## 2. `notify --resume` after the caller restarts

```sh
runpane notify --ui approve --title "TEST: spike 250 checks notify --resume; dismiss or answer anything" --context "..." --json &   # pid 32056
# no stdout while it waits; the card id comes from Pane's approvals table:
sqlite3 'file:~/.pane/sessions.db?mode=ro' "select id,state from approvals order by created_at desc limit 1"
# 4c452a37-…|waiting
kill 32056
# approvals row: expired|the asker stopped waiting
runpane notify --resume 4c452a37-54f9-4a20-8203-ace8307f6f90 --json
{"unavailable": "That question is no longer waiting: it was answered, closed or expired.", "next": "Ask in the terminal instead."}
```

I repeated this with a second `TEST:` card and `kill -9` to stand in for a crash. The card expired the same way
(`expired|the asker stopped waiting`).

- A card lives only as long as the process that posted it. `--resume <id>` only continues a `{waiting:true,id}` result, and the CLI
  contract says "`runpane mcp` asks for it only for clients whose tool calls time out". A CLI `notify` "waits with no time limit"
  and never returns `waiting`. So a CLI driver can't use the waiting-then-resume path. The help adds "call `runpane notify --resume <id>`
  right away" and "After 15 minutes on this loop Pane gives up", which suggests it isn't meant to cover a restart either.
  I didn't test that path, because the CLI can't reach it.
- A blocking `notify` prints nothing until it gets an answer or returns `waiting`, so a killed caller never received the id.
- For the driver: if the process holding a gate restarts, it should post the card again, using the gate's idempotency key so it
  posts one card, not two. The other route is the worker one: `runpane report --state blocked --question ...` from a tab, whose answer
  is typed into the tab and kept in the Session inbox. That route doesn't depend on an asker process staying alive.
- Both `TEST:` cards already expired themselves, so the owner has nothing to dismiss.

## 3. Joining usage events to a panel

Past data, read-only (`sqlite3 'file:~/.pane/sessions.db?mode=ro'`). Each panel's id is in `tool_panels.state.customState.agentSessionId`,
the same value `panels list --json` shows as `resumeId`:

```text
agentType | panels | with session id | joined to usage_events
claude    | 26     | 26              | 26
(none)    | 49     | 0               | 0      # diff, explorer, terminal, chat, browser tabs
usage_events by provider: claude 149,784 rows, codex 801 rows, pi 0 rows
```

Top Claude panels by message count, all joined on `agent_session_id`. The tokens include subagents, for example Sonnet rows inside
an Opus session:

```text
16510a30-… claude-opus-5-5   2638 msgs  in 5,488  out 2,176,345  cache read 581,742,539  cache write 15,304,497
16510a30-… claude-sonnet-5-5 1122 msgs  ...
```

The live Pi tab from question 1 (`resumeId a6e6b4f1-…`):

```sh
runpane panes cost --pane 32d73d85-… --json      # totalTokens 0, messageCount 0, byModel []
sqlite3 ... "select count(*) from usage_events where agent_session_id='a6e6b4f1-…'"   # 0
# ~/.pi/agent/sessions/--<worktree path>--/2026-11-18T23-28-00-799Z_a6e6b4f1-….jsonl:
#   model claude-haiku-5-5 ×3, usage {input 8, output 514, cacheRead 57,387, cacheWrite 29,164, totalTokens 87,073}
```

- **Claude:** per-step cost is `sum(usage_events where agent_session_id = panel.resumeId)`, grouped by model. Pane launches Claude
  with `--session-id <panelId>` (both spike tabs' launch lines show it), so for a tab the driver creates the id is known as soon as
  the tab exists. Older tabs in the database don't follow this (`c45fed8c` has `agentSessionId ef3ba731`), so read `resumeId` rather
  than assume it equals the panel id. The one catch is that rows show up only after Pane's indexer has read the transcript, so they
  arrive late.
- **Pi:** Pane only indexes Claude (`~/.claude/projects`) and Codex. To get a Pi step's cost, the driver reads the Pi session file named
  by `resumeId` and adds up `message.usage`. `panes cost` reports 0 for a Pane that ran only Pi.

## 4. Profile fan-out

I put three test profiles in `~/.pane/profiles/` and checked them with `runpane profiles list --json`:

```text
spike-fanout-list      outcomes: { ok: [left, right] }   valid=false  EDGE_TARGET_EMPTY "Step split, outcome ok points nowhere."
                                                                       STEP_UNREACHABLE "Step left can't be reached ..."
spike-fanout-parallel  split: { parallel: [left, right] }  valid=false  STEP_KIND "Step split is not an agent step, a command or an ask."
spike-seq              first → second (two run: steps)    valid=true
```

```sh
runpane profiles launch spike-fanout-list --prompt test --repo pane-spike-250-trusted --session $SID --yes --json
# {"ok":false,"error":{"code":"PROFILE_NOT_LAUNCHABLE","message":"spike-fanout-list can't launch: Step split, outcome ok points nowhere."}}

runpane profiles launch spike-seq --prompt "run A" ... --yes --json &   # run 9b509735, Pane a900e83f
runpane profiles launch spike-seq --prompt "run B" ... --yes --json &   # run bd89ae5f, Pane 603c8bae
runpane profiles runs --json
# 9b509735 ended  history [first → panel 746e3556, second → panel 8f696ab5]
# bd89ae5f ended  history [first → panel 01b86c20, second → panel 260e69b1]
runpane panels list --pane a900e83f --json
# Explorer, Diff, Terminal, First "exec /bin/sh -c 'echo first; sleep 2'", Second "exec /bin/sh -c 'echo second'"
```

- Within one run, steps go one at a time, each in a new tab in that run's Pane. The validator rejects any graph where one outcome
  leads to more than one step, and it rejects any unknown key.
- Two runs launched at the same moment both started and both ended, but each ran in its own new Pane and worktree.
  Same-worktree parallel tabs (for example review and QA side by side) aren't possible through profiles.
- For the driver: fan-out stays in `durable-run`. It opens several tabs in one Pane with `panels create` and waits on them with
  `runpane watch --until-event`, keeping one writer per worktree. Profiles aren't needed.

## Follow-ups for the driver (#248)

All four are filed as sub-issues of #248:

- Claude steps under Pane need the folder trust settled for each new worktree before the tab opens. That needs the owner's decision:
  https://github.com/ThangVuNguyenViet/software-factory/issues/268 (`needs-info`)
- A gate's card has to be posted again after the driver restarts; `notify --resume` doesn't recover it:
  https://github.com/ThangVuNguyenViet/software-factory/issues/269
- A Pi step's cost comes from Pi's own session file; Pane reports none:
  https://github.com/ThangVuNguyenViet/software-factory/issues/270
- A readiness block under `--wait` returns exit 1, not 4, so check `readiness.blocked` in the output:
  https://github.com/ThangVuNguyenViet/software-factory/issues/271
