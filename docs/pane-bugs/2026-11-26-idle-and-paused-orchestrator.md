# Pane bugs: one "idle" for two states, and a paused orchestrator that nothing wakes

Pane `runpane 2.4.253`, 2026-11-26, Session "Fix approval noise in software-factory"
(`__orchestration_session_52e69bfb-d8d6-488e-8241-13c22af598f3__`). Every JSON below is real output from that day,
cut to the fields that matter (`lastOutput` and long summaries removed).

## Bug 1: a worker waiting on the person and a finished worker are both "idle"

**Steps to reproduce**

1. In a Session, start two Pi workers.
2. Worker A finishes and runs `runpane report --state ready --pr <n>`. Worker B asks the person a question in its own
   chat and stops, with no `runpane report --state blocked`.
3. Look at both in Pane's UI, `runpane watch --session <s>`, `runpane sessions get` and `runpane panels list`.

**Expected:** two states: "done, waiting for review" and "waiting on the person". An orchestrator can wake on the second.

**Actual:** both are `idle` everywhere.

- `runpane sessions get --session <s> --json`: 77 of the Session's 210 activity rows read exactly
  `"kind": "idle", "message": "Agent state changed to idle."`, for finished workers, for workers between turns, and for
  the orchestrator itself.
- `runpane watch --session <s> --since 8000 --kinds agent.ready,agent.report,agent.report.missing --json`: every turn end
  is the same event, `"kind": "agent.ready", "from": "working", "to": "idle"`. The only difference is a `reason` string
  Pi happens to set:

  ```json
  {"gen": 8504, "kind": "agent.ready", "paneName": "fix4-loop-limit", "panelId": "2a8aac79-…", "agentType": "pi",
   "from": "working", "to": "idle", "reason": "program_status:idle"}
  {"gen": 8652, "kind": "agent.ready", "paneName": "fix4-loop-limit", "panelId": "2a8aac79-…", "agentType": "pi",
   "from": "working", "to": "idle", "reason": "program_status:done"}
  ```

- `runpane panels list --pane <p> --json` has no agent state field at all. A panel carries `initialized`, `running` and,
  only if the worker reported, `report`. A worker that is waiting on the person looks like one that never reported.
- `runpane agents status --panel <id> --json` returns one `status` (`"working"` for both panels checked) and the same
  `report` block; nothing says "needs the person".

**Impact:** the person cannot tell from the Pane list which tab needs them. An orchestrator either wakes on every idle
(noise: 77 in under 2.5 h here) or misses a worker that is waiting on a question. The default `runpane watch --follow`
turns idle into READY after 3 minutes, so a waiting worker shows as READY.

**Suggested fix:** split the state: `done` (turn ended, report filed), `waiting-on-person` (turn ended on a question,
or a prompt on screen), and `idle` (turn ended, nothing pending). Put it in `panels list`, `agents status`, the
`agent.ready` event (`to`) and the Pane list badge. Map an agent's own signal (Pi's `program_status`) onto it.

## Bug 2: an auto-paused orchestrator shows "not initialized", and a worker's report does not wake it

**Steps to reproduce**

1. Start a Session, let its orchestrator dispatch a worker, and leave the orchestrator idle for 2 hours.
2. Pane auto-pauses the orchestrator's tab.
3. Let the worker run `runpane report --state ready`.

**Expected:** the tab says "paused" and the report resumes the orchestrator (or offers to), so it can post the card.

**Actual:** the tab shows "not initialized" and stays stopped. The report waits in `runpane inbox` until the person
notices. Two Sessions were in this state on 2026-11-26:

```json
// runpane panels list --pane __orchestration_session_d7b9287f-…__terminal__ --json   ("Figure out how Pane works")
{"id": "__orchestration_panel___orchestration_session_d7b9287f-…___pi", "agentType": "pi",
 "initialized": false, "running": false,
 "paused": {"at": "2026-11-26T07:53:03.767Z", "by": "auto", "idleHours": 2}}

// runpane panels list --pane __orchestration_session_fca1f501-…__terminal__ --json   ("T-1 · Launch Baron Heritage")
{"id": "__orchestration_panel___orchestration_session_fca1f501-…___pi", "agentType": "pi",
 "initialized": false, "running": false,
 "paused": {"at": "2026-11-26T07:50:03.813Z", "by": "auto", "idleHours": 2}}
```

- `runpane inbox --session __orchestration_session_d7b9287f-…__ --json`: 27 unacknowledged worker reports
  (`"kind": "report"`), nothing to act on them.
- `runpane watch --session <s> --kinds panel.paused,panel.unpaused --include-shells --json` from gen 9000 lists the
  worker tabs paused at 07:50 (`"kind": "panel.paused", "reason": "auto"`) but no event for the orchestrator's own tab
  paused at 07:53. Nothing that watches the Session sees the orchestrator stop.
- `runpane help panels pause`: a paused tab "stays stopped through clicks, app restarts and updates, and
  `panels resume --session` and `--all-stopped` skip it". `panels resume --session` is not a recovery either.
- The only recovery is per tab, by hand:
  `runpane panels resume --panel <orchestrator-panel-id> --wait-ready --yes`.

**Impact:** a Session whose workers take longer than 2 hours stops without telling anyone. Finished PRs wait with no
Approvals card until the person opens the Session.

**Suggested fix:** show `paused (auto, idle 2 h)` instead of "not initialized"; don't auto-pause an orchestrator that has
live workers; when an `agent.report` or `agent.blocked` arrives for a Session whose orchestrator is auto-paused,
resume it (`--wait-ready`) and deliver the inbox; emit `panel.paused` for the orchestrator tab to the Session's watch.

## Also seen in this Session

- **"report missing" while a worker was still working.** `agent.report.missing` fired twice for `fix4-loop-limit`
  (panel `2a8aac79-…`): at 06:21:51, right after an `agent.ready` with `reason: program_status:done`, while the worker
  waited on a background test run (`⏵ bg9 python3 -m unittest tests.test_loop_guard …` on its screen); and at 07:52:14,
  2.5 minutes after that worker had already reported (`agent.report`, `state: ready`, PR #386, 07:49:47). The second is
  still in `runpane inbox`:

  ```json
  {"id": "in-dcc7377eb1fec3b022200345", "kind": "report.missing", "at": "2026-11-26T07:52:14.877Z",
   "paneName": "fix4-loop-limit", "panelId": "2a8aac79-512f-466d-ac40-05e16abfb464", "agentType": "pi",
   "lastOutputSource": "screen", "reason": "ready"}
  ```

  Fix: don't raise it while the agent has a background job running, and never after a report for the same work.

- **Pane can't interrupt a Pi tab.** `runpane panels submit --panel ca4047f5-… --input-file … --interrupt --yes --json`:

  ```json
  {"ok": false, "panelId": "ca4047f5-093d-4541-b99e-e38facf9f678", "inputBytes": 0, "verifiedSubmitted": false,
   "blocked": {"kind": "agent-prompt",
     "message": "Pane cannot safely interrupt this agent: composer readiness is not supported. No input was sent."}}
  ```

  Fix: support composer readiness for Pi, or queue the input until the turn ends.

- **`panels close` refuses a finished Pi tab.** `runpane panels close --panel 8ca0933b-… --yes --json` on the idle,
  reported-done `baron-pages` tab:

  ```json
  {"ok": false, "panelId": "8ca0933b-4883-4af5-84e7-e0023276bf50", "title": "baron-pages", "closed": false,
   "refused": {"code": "input-unknown", "message": "Pane cannot read the input of …"}}
  ```

  The orchestrator left the tab open. Fix: read Pi's composer, or let a tab that filed `report --state done|ready`
  close without the input check.
