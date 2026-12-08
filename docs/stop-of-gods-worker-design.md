# A stop of GOD's own worker is asked once, then GOD judges; a Waiting note on this Mac counts (sf#877)

Summary: on 8 Dec 2026 GOD's PR-triage worker ended a turn to wait on its checks, Orca sent a stop report, and the dispatcher filed this factory fix issue at once ("Task it hit: none known"); the worker reported done five minutes later. Three changes: a stop report of a worker no dispatcher task owns is asked once like any worker, and a second silent stop goes to GOD's chat, never to a fix issue; every worker GOD starts gets the Waiting note and worker_done lines in its brief, added by code; and the dispatcher reads a worker's Waiting note from Orca's progress note too, because on this Mac Orca never delivers a worker's status as mail. Size: small, one PR, built from this doc. The checked statechart is `docs/stop-of-gods-worker-visual.html`; the model, its configs (`<Red>-all.cfg`, `<Red>-god.cfg`), its view and the repro test are in `docs/stop-of-gods-worker-model/`.

## Terms

- **GOD's worker**: a worker GOD starts itself (ad hoc work: PR triage, merges, ops). No dispatcher task owns it; it reports to GOD. _Avoid_: unknown worker, orphan.
- **Stop report**: Orca's mail "Worker stopped without reporting" (GLOSSARY.md, sharpened here).
- **Waiting note**: a status whose subject starts with "Waiting:"; it now counts whether it arrives as mail (brother-vm) or is read from the worker's progress note in Orca (this Mac). _Avoid_: heartbeat.

(GLOSSARY.md is updated with these.)

## Why

The owner asked for no more "Worker stopped without reporting" noise from workers waiting on a run (5 Dec 2026); sf#656 (6 Dec) made a first silent stop ask the worker once. Yet this issue was filed for exactly that noise, plus two more stops of GOD's workers the same morning were attached to it as repeats.

## Diagnosis (diagnosing-bugs)

- **Loop**: `docs/stop-of-gods-worker-model/test_repro_877.py` (a copy of `~/tmp/877/test_repro_877.py`) drives `bin/dispatch event` (the router's entry) with the real 8 Dec stop report, on the `tests/test_dispatch_fixes.py` harness (fake gh and orca). Run with GOD's venv python.
- **Red**: `test_stop_of_a_worker_no_task_owns_files_no_fix_issue` files one issue "Fix: worker ended without worker_done", "Task it hit: none known", the symptom of this issue.
- **Cause 1 (confirmed)**: `event_one` in `bin/dispatch` asks once only when `frontdesk.owning` finds the worker on a task (`ref is not None`). GOD's worker ctx_f12c60bf0848 (run run_2546ab3e7fc5, GOD's Run) is on no task, so the stop skipped the ask, `fixes.classify` read it as `no-worker-done`, and `failed()` filed with no task. GOD's chat never saw it (the line was `handled: true`). Router log: `2026-12-08T04:52:57Z fix-filed no-worker-done 877`; the worker_done came at 04:57:50 (GOD's session log).
- **Cause 2 (confirmed)**: GOD started that worker with a hand-written `--spec` (GOD's session log, 04:33:38) that has no Waiting note rule; task workers get it from `dispatcher/workers.py` `WAIT_BRIEF`. The worker's last line was "Waiting on the background check runs (bg2 carehub, bg3 sf#876)."
- **Cause 3 (found while grilling, confirmed)**: on this Mac `orca orchestration send --type status` from a worker is "Recorded as passive progress note on task ... NOT delivered as mail" (Orca 1.4.290; this session's own Waiting note, 07:11 UTC). Every entry in GOD's `waiting-workers/` folder is a brother-vm worker; no Mac worker's note has ever reached the dispatcher. Orca keeps the note: `worker-show --dispatch <ctx> --json` has `progress` and `progressUpdatedAt`.
- Ruled out: a delivery that hid the note behind another mail (sf#655's cause): the router log shows a one-mail delivery.

The checked statechart (`docs/stop-of-gods-worker-model/StopReport.tla`, TLC; rerun: `~/.agents/skills/statechart/scripts/statechart StopReport.tla --config None-all.cfg --view view.mjs --out <dir>` with `TLA2TOOLS=$HOME/.dsh/tools/tla2tools.jar JAVA=/usr/bin/java`): today's flow breaks "no fix issue for GOD's worker" and "ask first" in two steps (silent stop, file fix); the proposal holds all four rules (no fix issue for GOD's worker, a Waiting note means no news, no stop is lost, ask first). Each rule has a red twin (`Red = "Today" | "Drop" | "NoNote"`) that breaks it.

## Locked decisions (owner, 8 Dec 2026, on the grill page)

### Q1: a silent stop of GOD's worker is asked once, then GOD's chat judges

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Ask once like any worker; a second silent stop goes to GOD's chat; never a factory fix issue** | good | good | good | mixed |
| B. Every stop straight to GOD's chat, no ask | mixed | mixed | good | mixed |
| C. Ask once; a second silent stop files a fix issue as today | mixed | mixed | mixed | good |
| D. Drop them | poor | poor | poor | good |

**A** (owner accepted). The worker alone knows whether it waits, is done or is stuck; GOD started it and holds its context. B lost: a GOD turn for every forgotten note. C lost: a design session about the factory for ad hoc work. D lost: a stuck worker goes unseen. Weakest axis of A: one extra worker turn per forgotten note.

### Q2: GOD's worker starts carry the Waiting note rule, added by code

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. GOD's worker start appends the Waiting note and worker_done lines to every brief, in code** | good | good | good | good |
| B. A line in GOD's instructions to write it into each brief | mixed | mixed | mixed | good |
| C. No, the ask is enough | mixed | mixed | good | mixed |

**A** (owner accepted). A rule GOD's model must remember is what failed here.

### Q4: a Waiting note is read from the worker's progress note in Orca too

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. On a stop report, also read the worker's progress note; "Waiting:" written in the last 6 hours makes the stop no news** | good | good | good | good |
| B. Change every brief to a mail type Orca delivers | mixed | mixed | poor | mixed |
| C. Leave it, the ask catches it | poor | poor | mixed | mixed |

**A** (owner accepted). The note is already kept by Orca with its time; one lookup per stop report makes the rule work on both machines with no brief change.

## Routine choices

- Q3: one fix PR closes #877 and covers its two repeats; sf#881 (a provider sign-in error read as a missing worker_done) stays with its own design session (owner accepted).

## Spec

### 1. Ask once for any worker (bin/dispatch `event_one`, dispatcher/askrelay.py `relay`)

- `ask_stopped(state, task, ref)` takes a dispatch id when no task owns the worker: `workers.send` needs a `WorkerRef` (it binds the worker's Run first, ADR 0004); build one from the same `worker-show --dispatch <ctx> --json` read that section 2 makes (its `runId`; machine `local`, or the `server` it names), so the same message goes out (`orca orchestration send --to dispatch:<ctx> --type handoff`).
- In `event_one` and `relay`, verdict `'ask'` with `ref is None` and a dispatch id asks the same way (no `waits_for_owner` check: there is no task).
- Verdict `'file'` with `task is None` (asked already and silent again): return `{'action': 'event', 'type': 'escalation', 'handled': False, 'why': 'a worker no task owns stopped again after the ask'}` so the router hands the mail to GOD's chat. `relay` (the loop's mail path) calls no `on_escalation` for it and leaves it for GOD (it already prints nothing for the owner).
- A stop of a worker no task owns never reaches `failed()` with `task is None` for kind `no-worker-done`. Other failure kinds (network, provider, not-ready) keep their rules.

### 2. Waiting note from Orca's progress note (dispatcher/askrelay.py)

```python
def progress_waiting(dispatch: Optional[str], now: Optional[float] = None) -> bool:
    """The worker's progress note in Orca (`orca orchestration worker-show --dispatch <ctx> --json`: progress, progressUpdatedAt)
    starts with "Waiting" and was written in the last WAIT_HOURS. On this Mac a worker's status send is kept there, never mailed (sf#877)."""
```

- `stop_verdict` returns `'quiet'` when `waiting(state, dispatch, now)` or `progress_waiting(dispatch, now)`. The Orca read happens only for a stop report (never on other mail), with a short timeout; a failed read counts as no note.
- A remote worker (`server=` in worker-show, data "as of" a past time) is read the same way; its mail path stays as today.

### 3. GOD's worker starts carry the rule (god/extensions/god-router.ts, `orca` tool)

- When GOD's `orca` tool runs `orchestration worker-start` with `--spec` or `--spec-file`, append one block to the spec text (a `--spec-file` is copied to GOD's state folder with the block appended):

```
Before you end a turn to wait on a long run (a test suite, a build, a deploy, a CI check), send one status first:
`orca orchestration send --type status --subject "Waiting: <what runs>" --body "<what you do when it ends>"`; then end your turn.
When the job is done, send worker_done once.
```

- The text is the dispatcher's `WAIT_BRIEF` wording; one constant, shared or copied with a test that they match.
- `orchestration send --type handoff` to a warm worker is unchanged.

## Interfaces and seams

```python
# dispatcher/askrelay.py
def progress_waiting(dispatch: Optional[str], now: Optional[float] = None) -> bool: ...
def stop_verdict(state: Path, dispatch: Optional[str], text: str, now: Optional[float] = None) -> str: ...  # + progress note
def ask_stopped(state: Path, task, ref=None, dispatch: Optional[str] = None) -> bool: ...  # dispatch when no task owns it
```

```ts
// god/extensions/god-router.ts
export function withWorkerRules(args: string[], files?: {flag: string, content: string}[]): {args: string[], files?: ...}
```

## Test plan

Tests at the `bin/dispatch event` seam with fake gh and orca (`tests/test_dispatch_fixes.py`), each written red first:

1. The real 8 Dec stop report of ctx_f12c60bf0848, no task owns it: no fix issue; one `orca orchestration send --to dispatch:ctx_f12c60bf0848` (the ask); line `asked: true` (the repro, red today).
2. The same stop a second time after the ask: no fix issue; the line is `handled: false` so the router hands it to GOD's chat.
3. A stop report for a worker whose Orca progress note is "Waiting: the full suite" written 10 minutes ago (fake `worker-show --json`): dropped, no ask, no issue; the same note written 7 hours ago: asked.
4. `askrelay.relay` (the loop path) with the stop of a worker no task owns: asked; a second: not filed.
5. Task workers keep sf#656's behaviour (the existing tests stay green).
6. god-router: a `worker-start --spec "<x>"` call reaches orca with the Waiting block appended; a `--spec-file` likewise; a `send` call is unchanged (node test beside the extension's existing tests).

Formal model: the checked statechart above (`StopReport.tla`, its four rules and red twins) goes into the repo under `tests/models/stop-report/` with its config, and the implementor replays its `paths.json` against `event_one` per the statechart skill (section b), since this is a small state machine per worker (note, asked, outcome) where a wrong edge files issues or loses a stuck worker. No user-level verification run: no screen or user flow changes.

## Constraints

- A Waiting note keeps a stop report quiet for 6 hours after it was written, by mail or by Orca's progress note (owner, 8 Dec 2026: "Keep: 6 hours, the same for both kinds of note"; the window is sf#656's).
- A worker no task owns is asked once per 6 hours, the same as a task worker (owner, Q1: "Ask it once like any worker").
- A stop report of a worker no task owns never files a factory fix issue (owner, Q1).

## Out of scope

- sf#881: a provider error (403, OAuth) in a stop report's last output read as `no-worker-done` (its own session).
- Changing Orca so a Mac worker's status is delivered as mail.
- What GOD's chat does with a second silent stop beyond seeing it (its SOUL already says it judges and relays its workers).

## Risks

- The Orca read adds a subprocess per stop report; bounded by a short timeout and only on stop reports.
- A worker that writes "Waiting:" and then truly dies stays quiet for up to 6 hours (as today on brother-vm).

## Deferred / open threads

None.
