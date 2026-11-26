# Bug: Autopilot goes blind: its one-shot watch exits after one event and Pane stops waking it after three carry-ons

Severity: high (a card waited 37 minutes unseen with Autopilot running; nothing on screen said so)
Environment: Pane 2.4.253 on macOS (macbook-pro), Autopilot run `2026-11-26T05-26-36-717-93cd75`, Pi agent in Autopilot's tab.
Source read: greenfield-inc/Pane `main` at `acb3d8146547a540ca2f71864bd6641e917cb5a9` (2026-11-26), read-only.
First seen: 2026-11-26, 16:52 to 18:37 (retro `~/.pane/autopilot/runs/2026-11-26T05-26-36-717-93cd75/docs/retro-workflow-bugs-2026-11-26.html`,
bugs 2a, 4b, 5e; recommendation R3; software-factory#410).

## Repro

1. Start Autopilot (Start in the Autopilot view). It arms the skill's watch:
   `runpane watch --as autopilot --kinds item.created,item.answered,session.created,session.archived,orchestrator.turn_ended --until-event --json`.
2. Let a backlog of items be created while it works. The watch returns on the first one; Autopilot handles it and ends its turn
   without arming the watch again.
3. Leave Autopilot idle with nobody answering. Pane sends `[Pane · Carry on]` after 3 minutes, three times in a row, then stops.
4. Have any Session ask the person a question (`runpane notify ...`), so an `item.created` is journalled.

## Expected

The new item reaches Autopilot within a minute: it reads `runpane autopilot waiting`, updates its queue and brings the card to the person.

## Actual

Nothing wakes Autopilot. The item waits in Approvals until the person opens Autopilot. On 2026-11-26 the watch armed at 16:52 drained
the backlog and exited; the carry-ons ran out; card `8e7ffe46` (baron #105) was created at about 18:00 and reached Autopilot's
stack only at 18:37. Later, asked about the card, Autopilot said it had dropped without reading its state (it was still waiting).

## Evidence

The retro page above is on the Mac. It could not be read from this machine on 2026-11-26 (`runpane workspace macbook-pro read ...`:
"Could not reach Pane on macbook-pro (https://o2kpp22wsihc6adn.runpane.net): Client network socket disconnected before secure TLS
connection was established"), so the times above are from software-factory#410, which quotes it. The code below is quoted, not summarised.

- `main/src/services/autopilot/autopilotManager.ts:117-121`:

  ```ts
  /** D-146: Autopilot drives the conversation. Idle this long while running, Pane wakes it to carry on. */
  const DRIVE_IDLE_MS = 3 * 60_000;
  /** Wake-ups in a row with no turn the person (or an event) started; then it waits for one. */
  const DRIVE_MAX_IN_A_ROW = 3;
  ```

- `autopilotManager.ts:250-268` (`drive`): the count starts over only when the agent is already busy with a turn Pane did not start
  (`:255`, `if (!this.carryOnSent) this.carryOnsInARow = 0;`); after three, `:259` returns with no timer
  (`if (this.carryOnsInARow >= DRIVE_MAX_IN_A_ROW) return;`). The "(or an event)" in the comment depends on the agent's own watch
  being armed. The only other reset is `:758`, on `stopped`.
- `autopilotManager.ts:187` subscribes to the notify queue, but `onNotifyChanged` (`:620-635`) only resolves stack entries and emits a
  change. It never sends Autopilot a line and never touches `carryOnsInARow`.
- `main/src/services/autopilot/autopilotEvents.ts:50` and `:55` journal `item.created` and `item.answered`. Delivery depends on
  a watch that names those kinds, and Autopilot's watch is one-shot.
- Skill `main/src/services/paneChatBundle/skills/pane-autopilot/SKILL.md:487-505` (Staying awake): "When it returns, act on it ...
  then arm it again". Re-arming is left to the model, and that step failed here.
- `autopilotManager.ts:584-591` (`waiting()`) keeps only `item.state === 'waiting'`. `main/src/ipc/autopilot.ts:201-205`
  (`runpane:autopilot:waiting`) takes no options, and `packages/runpane/src/autopilot.ts:302-313` (`runAutopilotWaiting`) passes none.
  Once an item is answered or expires, it drops out of `runpane autopilot waiting` with no way to list it. When Autopilot was asked
  about 8e7ffe46 it had nothing to read and guessed.

## Likely locus

- `main/src/services/autopilot/autopilotManager.ts` `drive` (`:250-268`) and `onNotifyChanged` (`:620-635`). Confidence: high.
- `main/src/services/autopilot/autopilotEvents.ts` `connectAutopilotEvents` (`:40-60`), which already sees each created and answered
  item. Confidence: medium (one possible place for the wake).
- `main/src/ipc/autopilot.ts:201` and `packages/runpane/src/autopilot.ts:302` for `--recent`. Confidence: high.
- `main/src/services/paneChatBundle/skills/pane-autopilot/SKILL.md:315` and `:487-505`. Confidence: high.

## Hypotheses

Ranked. None chosen.

1. Pane relies on the agent's own one-shot watch to see new items. Once the agent fails to re-arm it, the only wake left is the
   carry-on, and that is capped at three in a row. Nothing on the Pane side wakes Autopilot for an item, so it goes blind.
2. The cap is reset only by a turn Pane did not start (`:255`). An `item.created` that arrives while the agent is idle cannot reset it,
   because no turn starts. So after three carry-ons even a correctly journalled event changes nothing unless the agent is watching.
3. The "dropped" claim comes from `autopilot waiting` showing only waiting items. An item that left the list gives no state to read,
   and the skill does not say to read the state before reporting.

## Asked of Pane

1. **Wake Autopilot on `item.created` and `item.answered` itself.** While Autopilot is `running` and not in Sentinel, an item that
   starts or stops waiting (the same diff `autopilotEvents.ts:46-58` makes, Autopilot's own questions excluded as at `:50`) sends
   one line to its tab, for example
   `[Pane · New item] <id> (<Session>): <title>. Read runpane autopilot waiting and update your queue.` Batch the lines that arrive
   within a few seconds into one.
2. **Reset the carry-on count on `item.created`.** In `onNotifyChanged` (or wherever 1 lands), set `carryOnsInARow = 0` and re-run
   `drive(panelId)` when a new item waits, so `DRIVE_MAX_IN_A_ROW` (`:120`) caps carry-ons with nothing new and never hides new work.
3. **`runpane autopilot waiting --recent 2h`.** Also list items answered or expired in the window, each with its `state`
   (`answered` or `expired`), when it ended, who ended it (person, Autopilot, orchestrator, Pane) and the `item.answered` reason.
   It needs `--json` and the same grouping. `waiting()` (`:584`) currently keeps only `state === 'waiting'`.
4. **The skill's line.** In `paneChatBundle/skills/pane-autopilot/SKILL.md`, after "Say an item was answered only when its `state` is
   `answered`." (`:315`), add exactly:

   > Read a card's state before saying it dropped: `runpane autopilot waiting --recent 2h --json`, or its `item.answered` watch entry, and say what that shows, not what you guess.

   Software-factory ships no copy of this skill, so the line is filed here.

## Until then (software-factory)

software-factory runs a watcher that re-arms itself, `pane/steps/autopilot-watch run` (`pane/autopilot_watch.py`, software-factory#410).
It is one process that runs `runpane watch --until-event` forever from a cursor kept in a file. It is an anonymous watch, so it never
takes over `--as autopilot`. For each `item.created`, `item.answered`, `session.created` and `session.archived` it types one line
into Autopilot's tab with `runpane panels submit`. That turn was not started by Pane, so Pane's count starts over at
`autopilotManager.ts:255`. It does not replace items 1 to 4 above: it is a second process the person must keep running
(`launchd/dev.dartdesk.autopilot-watch.plist`), and it cannot list answered items.

## Gone when

- With Autopilot running and idle after three `[Pane · Carry on]` lines, a new `runpane notify` item makes Pane send Autopilot a line
  within a minute, with software-factory's watcher stopped and the agent's own watch not armed (a test in `autopilotManager.test.ts`
  with a fake clock: three carry-ons, then `notify` changes, then a sent line and `carryOnsInARow === 0`).
- `runpane autopilot waiting --recent 2h --json` lists an item answered 10 minutes ago with `state: "answered"` and one that expired
  with `state: "expired"` and its reason.
- The pane-autopilot skill carries the line in item 4.

Route: direct-to-implementation
Not doing here: fix, refactor, plan

Files allowed: `main/src/services/autopilot/autopilotManager.ts`, `main/src/services/autopilot/autopilotEvents.ts`,
`main/src/ipc/autopilot.ts`, `packages/runpane/src/autopilot.ts` (and its generated contract), `shared/types/autopilot.ts`,
`main/src/services/paneChatBundle/skills/pane-autopilot/SKILL.md`, and their tests.
Constraints: Autopilot's own questions stay excluded from the wake (as at `autopilotEvents.ts:50`). No wake while paused, stopped or in
Sentinel (Sentinel has its own checks). The wake line starts with `[Pane · ` so `initialize()` drops it on a restart (`:229`).
Ask first: whether the wake is a new `[Pane · …]` line or reuses `[Pane · Go on]`.
Escalate if: the cause turns out to be outside the files above, or the fix needs a design choice.
