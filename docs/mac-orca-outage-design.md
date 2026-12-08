# Orca on the Mac not running is waited out, never filed (sf#863)

When Orca on the Mac is not running (`runtime_unavailable`: "Could not read Orca runtime metadata at …/orca-runtime.json"), the
dispatcher treats it as an outage of the whole tick, the same way sf#731 (ADR 0034) treats a VM whose Orca does not answer: every task
waits, no resume note is written, no fix issue is filed, and one log line is written an hour. After 10 minutes down the dispatcher
reopens Orca once in the background (`open -g -a Orca`, never taking focus); after 30 minutes down one line goes on the owner's waiting
list, and it clears itself when Orca runs again. The checked statechart is `docs/mac-orca-outage-visual.html` (Proposed.tla; Today.tla
shows the bug). Size: small, one ticket (this issue), built in one PR. #864 is the same failure (worker-show instead of run-use) and is
closed by this fix.

## Terms

- **Mac Orca outage**: Orca on the Mac is not running, so no `orca` command answers (`runtime_unavailable`, the runtime metadata file
  missing). Every Orca call goes through the Mac's Orca, including calls to brother-vm and my-pc, so every task is affected. Avoid: tick
  error, factory bug, local Orca error.
- **Orca outage** (sf#731): a VM's Orca that does not answer the Mac (`remote_runtime_unavailable`, `runtime_timeout`). Only that VM's
  tasks wait.
- **Fix issue**: the issue the dispatcher files in software-factory when a run fails, labelled `fix`, one per failure signature.

## Why

7 Dec 2026 18:32 UTC (8 Dec 01:32 ICT) to 8 Dec 10:20 ICT: the Orca app on the Mac was not running (its terminal host kept the loop's
terminal alive, so the loop kept ticking). Each tick, `orca orchestration run-use` and `worker-show` failed for every task with
`runtime_unavailable`. `bin/dispatch#tick` caught the `OrcaError`, `fixes.classify` matched nothing, so it took `fixes.tick_error`
(transient: one `resumed-<digest>` note on each of about 90 tasks, then a fix issue on the next error). Result: #863 (run-use) and #864
(worker-show), plus a resume note on every task and 168 error lines in `loop.log`; housekeeping also raised on its own run-use every 10
minutes. The sf#731 design said "A `local` Orca error is not an outage (the Mac's own Orca failing is a real failure)", a routine choice
nobody asked the owner about; this night shows Orca not running is an outage like a VM's, not a code bug. Reproduced from the code:
`workers.OUTAGE` matches only `remote_runtime_unavailable`, and `_orca` raises `MachineDown` only for a call with `--environment`.

## Locked decisions

### 1. Orca not running on the Mac: the whole tick waits (owner: pending, recommended)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **The whole tick waits: the first `runtime_unavailable` marks the Mac down, every task is said as `wait`, no note, no fix issue** | good | good | mixed | good |
| Today: one note per task, then a fix issue per signature | poor | poor | mixed | poor |

### 2. The dispatcher reopens Orca once, in the background, after 10 minutes down (owner: pending, recommended)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **Reopen once per outage with `open -g -a Orca` after 10 minutes; the waiting-list line after 30 minutes if it is still down** | good | good | mixed | good |
| Never reopen; only the waiting-list line after 30 minutes | mixed | good | good | good |

The weakest axis of the pick is risk: when the owner quit Orca on purpose, it comes back 10 minutes later. Quitting Orca does not stop the
dispatcher anyway (on 8 Dec the loop kept ticking in Orca's terminal host), so a deliberate stop is stopping the loop, not quitting Orca.

## Routine choices

- Recognised by Orca's error code in the message, never the path: `runtime_unavailable` not preceded by `remote_`, or "Could not read
  Orca runtime metadata". `_orca` raises `MachineDown('local', message)` for it, whatever the call's `--environment`.
- The Mac marked down stays down for the rest of the tick: no further Orca call is made that tick (one failed call per tick, not one
  per task), tasks on brother-vm and my-pc wait too, and housekeeping's run-use (`dispatcher/host.py#bind_runs` and the Run bind it raised from on 8 Dec) is skipped and said once.
- The waiting-list line uses sf#731's `reach.outages` with machine `local`, worded "Orca on the Mac has not run since 01:32; 91 tasks
  wait. The dispatcher reopened it at 01:42." and cleared when Orca answers.
- The reopen is recorded in `<state>/unreachable/local.reopened` so a loop restart does not reopen twice in one outage.
- #864 (same failure, worker-show) is closed as a duplicate of this issue when the PR merges (`Closes #863, closes #864`).

## Interfaces and seams

```python
# dispatcher/workers.py
LOCAL_OUTAGE = re.compile(r'(?<!remote_)runtime_unavailable|Could not read Orca runtime metadata', re.I)
# _orca(cmd): when local is already down this tick, raise MachineDown('local', ...) without calling orca;
#             when the error matches LOCAL_OUTAGE, reach.mark_down('local', why, LOG_STATE) and raise MachineDown('local', message)

# dispatcher/reach.py
def reopen_orca(state: Path, now: float | None = None, after_minutes: int = 10) -> bool
#   once per outage (the .reopened mark beside local.since): runs `open -g -a Orca`; True when it ran this call

# bin/dispatch#tick
#   except workers.MachineDown as err with err.machine == 'local': every remaining task -> say(task, 'wait', why='held: Orca on the Mac is not running')
#   (same as the sf#731 branch, keyed by machine); after the loop: reach.reopen_orca(state) when local is down
# dispatcher/host.py#bind_runs and housekeeping: a MachineDown('local') is said once, never raised as housekeeping's error
```

## Verification

- **Formal model, yes**: state across ticks and a retry-once (the reopen) are where this bug lives. `Proposed.tla` and `Today.tla`
  (copies in `tests/models/mac-orca-outage/`) are checked in the test suite like `tests/models/machine-outage/`; each action names its
  handler (`_orca`, `reach.mark_down`, `reach.back_up`, `reach.reopen_orca`, `tick`), and every path of `paths.json` is replayed against
  `tick` with the fake Orca of `test_dispatch_tracer` answering `runtime_unavailable`. Rules: an outage never files; after 30 minutes
  down the line is on the waiting list; the line is there only while Orca is down; at most one reopen per outage.
- **No user-level verify run**: the owner sees one waiting-list line; a unit test on `askpage.write_waiting`'s input covers it.

## Test plan

1. Regression from the real log: two ticks where every Orca call fails with the 8 Dec message (run-use and worker-show) for three
   tasks, one on brother-vm: no fix issue, no `resumed-` note, every task said `wait`, exactly one Orca call per tick.
2. `remote_runtime_unavailable` from brother-vm still takes the sf#731 path (only that VM's tasks wait).
3. 9 minutes down: no reopen; 11 minutes: one `open -g -a Orca`; 40 minutes and a loop restart: still one.
4. 29 minutes down: no waiting line; 31: one line naming the Mac, since-time and task count; Orca answers: line gone.
5. Housekeeping while the Mac is down: no exception, one line.
6. TLC model check of `Proposed.tla` (rules hold) and `Today.tla` (OutageNeverFiles breaks), and the replayed paths.

## Constraints

- The dispatcher reopens Orca at most once per outage, and only after 10 minutes down: proposed.
- The reopen runs in the background (`open -g`), never taking the owner's focus: proposed.
- The owner hears of a Mac Orca outage only after 30 minutes down, as one waiting-list line that clears itself: owner, 7 Dec 2026 (sf#731
  decision 2, "accepted"), extended to the Mac: proposed.

## Out of scope

- Why Orca on the Mac stopped (quit, update, crash): an operations matter; nothing in Crashpad or DiagnosticReports for 8 Dec 01:32.
- GitHub network errors in the same night (`GhError … read tcp`): a separate failure with its own path.
- Moving tasks or the loop off the Mac.

## Risks

- An Orca error message that changes wording falls back to today's path (one fix issue a day, thanks to sf#731 decision 3).
- An owner who quits Orca on purpose sees it come back after 10 minutes (decision 2).

## Deferred

None.

## Open threads

None.
