# A worker's dispatch command never files a false "dispatcher tick raised" (sf#703)

Design doc and spec for sf#703, from the design session of 7 Dec 2026. A worker's own `bin/dispatch` command runs an extra tick right after it records (sf#597). Orca refuses a worker the dispatcher's Run (`worker_cannot_coordinate_own_run`, no effects applied), the tick's per-task catch files that refusal as a factory failure, and a design session starts on a false issue. sf#623 was the same failure; its guard sits around the whole tick in `tick_now`, which the per-task catch never lets the error reach.

Owner's answers (7 Dec 2026, 19:38 UTC, grill page): accepted the recommendation on all three questions (Q1 A, Q2 A, Q3 "Approve spec"). STATUS: spec approved by the owner (7 Dec 2026).

## Terms

- **tick now**: the extra tick a dispatch command runs right after it records something, so the next step starts sooner than the 1-minute loop (sf#597). Avoid: immediate tick, eager tick.
- **own-Run refusal**: Orca's answer when a worker tries to coordinate the Run it works in (`worker_cannot_coordinate_own_run`); Orca applies nothing. Avoid: tick crash.

## Diagnosis (diagnosing-bugs)

- **Reproduce.** From this design session (a worker in `run_9846c507a3d5`), `orca orchestration run-use --id run_9846c507a3d5` prints the exact error in the issue, in 0.28 s, "No effects were applied".
- **Path.** Worker ctx_b9fd207a0b24 (sf#686) ran a recording command (`state`, `worker-done`, `approve`, ...) → `tick_now` (the loop's heartbeat is fresh on the Mac) → `tick` → `tick_task` → a step that sends or starts → `workers._bind` → `_orca(['orchestration','run-use','--id',run])` with no `--from` (a worker session has `ORCA_AGENT_SESSION_ID`, so `_caller` adds none) → `OrcaError` → the per-task `except (... workers.OrcaError ...)` in `tick` → `failed(task, fixes.tick_error(...))` → `fixes.file` opened #703.
- **Why #623 did not catch it.** #623 added two guards: `host.bind_runs` ignores the refusal, and `tick_now`'s `except` returns quietly on it. Both are above the per-task catch, which handles the error first.
- **Why the environment cannot tell.** A worker session and the dispatcher loop's Orca terminal both carry `ORCA_AGENT_SESSION_ID` / `ORCA_TERMINAL_HANDLE`; only Orca knows who works in which Run.
- **A worker's tick is half a tick.** This session's own `grill-ready` ticked all 30 tasks and moved sf#682 to build (a label step, no Orca call); only the steps that send or start reach Orca and are refused. So the tick a worker runs does the gh-only steps and fails the Orca ones, task by task.
- **Harm.** None to work: the loop, as GOD, did the same step within a minute. The harm is the false fix issue (#623, #703) and the design session it starts. The dispatcher's fold guess (into #691, workspace lifetime) was wrong; #703 was reopened with `separate`.

## Locked decisions

1. **A worker's command skips the tick it cannot run** (Q1 A, accepted): before tick-now, the command asks Orca once (`run-use` on the local machine's Run); on the own-Run refusal it only records and the 1-minute loop ticks as GOD. GOD's own commands keep the instant tick. Inside `tick`, an own-Run refusal is never filed as a fix issue; it stops that tick and `tick_now` returns quietly. Rejected: B (keep ticking, stop at the first refusal: a worker's tick still does half the tasks' steps first), C (drop tick-now everywhere: GOD loses up to a minute per command).
2. **#703 runs as its own task** (Q2 A, accepted), not folded into #691: different cause, and #691's spec was already approved.
3. **Spec approved** (Q3, "Approve spec").

## Interfaces and seams

```python
# dispatcher/workers.py
OWN_RUN = re.compile(r'worker_cannot_coordinate_own_run')

def own_run_refusal(err) -> bool:
    """True when an Orca error is the own-Run refusal: a worker's command reached a step only the dispatcher may run."""

def may_coordinate(run: str) -> bool:
    """One `orca orchestration run-use --id <run>` as this caller. False on the own-Run refusal (Orca applies nothing);
    True when bound; any other Orca error raises OrcaError as today."""

# bin/dispatch
def tick_now(config, state: Path) -> None:
    # after dryrun.active() / host.fresh(): when the local machine's Run is set and not workers.may_coordinate(run): return
    # (the command only records; the 1-minute loop ticks as GOD)

def tick(config, state: Path) -> int:
    # per-task except: when workers.own_run_refusal(err): stop the tick (raise it to the caller, so tick_now returns quietly);
    # never call failed() for it
```

## Test plan

- `tests/test_dispatch_tick_now.py` (new): with a fake `orca` that refuses `run-use` with the own-Run refusal, `tick_now` does not call `tick` and files nothing; with a fake that accepts, `tick` runs once.
- Same file: a `tick` whose task step raises `OrcaError('... worker_cannot_coordinate_own_run ...')` calls neither `failed` nor `fixes.file`, and the error stops the tick (the next task is not stepped); a different `OrcaError` still files as today.
- `workers.may_coordinate`: refused → False, bound → True, other error → raises.
- `python3 tests/run_all.py` green.

Verification run: none. No flow the owner sees changes, and the fix is one guard with no states, retries or concurrency beyond today's (the tick lock is untouched), so no statechart or formal model; the regression tests above pin the path.

## Out of scope

- The 1-minute loop interval and sf#597's tick-now for GOD's own commands (kept).
- The dispatcher's fold guess that put #703 under #691 (a classifier judgement; the `separate` label already corrects one case).
- #691 (page servers and workspace lifetime).

## Size

Small: two functions in `dispatcher/workers.py`, two guards in `bin/dispatch`, one test file. One ticket, #703 itself.
