# Keep the dispatcher's fast tick near one minute (sf#774)

On the Mac, the dispatcher's fast tick ran every 2 to 5.5 minutes instead of about once a minute, so a dead owner page waited that long before it came back. One loop round did everything in a row and then slept 60 s. Under this change:
- housekeeping and the page keeper run in their own processes beside the ticks (ADR 0036);
- each worker's state comes from the worker list the tick already reads;
- a tick starts on the minute, with 15 s of rest after an overrun (ADR 0037);
- every tick records how long each of its parts took, and a loop that stays slow files one fix issue.

The research is in `docs/research/tick-speed-2026-12-07.md`, and the picture is `docs/tick-speed-visual.html` (today and the proposal as waterfalls).

Size: **medium**, one ticket, built by one implementor. It is a single flow (the loop in `dispatcher/host.py` and the parts of `bin/dispatch` it calls). Its pieces share `host.loop` and the tick line, so splitting them would only make PRs that conflict with each other.

## Terms

- **Fast tick**: one pass of the dispatcher over every open task: read the issues, act, write the waiting list. It starts every minute. _Avoid_: poll, cycle.
- **Loop round**: everything the loop does between two fast ticks. That is the tick and its mail, starting housekeeping and the page keeper when they are due, the rest until the next minute, and pulling main. _Avoid_: iteration.
- **Housekeeping**: the slow upkeep every 10 minutes, now in its own process. It covers wt-cap on each machine over ssh, sync, install, outcomes, weekly metrics, the wiki lint and doctor. _Avoid_: maintenance job.
- **Page keeper**: the check every 30 s, in its own process, that every owner page on the waiting list answers; it serves a dead page again. _Avoid_: watchdog.
- **Gap**: the seconds between the starts of two fast ticks. The goal is 60.

## Why

The owner's words on the issue: "The dispatcher's fast tick takes 2 to 5.5 minutes on the Mac instead of about one ... so a dead review page waits that long before it is served again ... Find what makes a tick slow and keep it near one minute."

## Locked decisions

### Q1. Housekeeping runs beside the ticks, as its own process (ADR 0036)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Own process every 10 min, never two at once** | good | good | mixed | good |
| B. Split into slices after each tick | mixed | mixed | good | good |
| C. Leave it inline | poor | poor | good | good |

Rejected:
- B still delays every tick by a slice, and the slow part (ssh to a sleeping machine) cannot be sliced.
- C is the cause of the longest gap (331 s).

The remaining risk in A: wt-cap could remove a workspace in the same moment a tick starts a worker in it. wt-cap already deletes only merged worktrees of closed tasks (ADR 0030), and a closed task never starts a worker.

### Q2. The page keeper runs every 30 s, as its own process (ADR 0036)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Own process every 30 s from the loop, never two at once** | good | good | good | mixed |
| B. A timer inside the page server | good | mixed | mixed | good |
| C. Keep it in the tick | mixed | good | good | good |

Rejected:
- B would make the keeper die with the server it is meant to restart.
- C would keep a dead page waiting for a whole tick and the rest that follows it.

### Q4. A tick starts 60 s after the last one started; after an overrun, 15 s of rest (ADR 0037)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Fixed rate, 15 s of rest after an overrun** | good | good | good | mixed |
| B. Fixed rate, start at once after an overrun | good | good | poor | poor |
| C. Keep the 60 s wait after the work | poor | mixed | good | good |

Rejected:
- B would run back-to-back ticks in a slow hour, against the 5,000 GitHub calls an hour that the owner's account shares with every worker.
- C is the cause of the 2 to 3 minute gaps.

### Q5. Every tick is timed; a loop that stays slow files one fix issue (ADR 0037)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| A. Timing per part, shown by stats, nothing sent | good | good | mixed | good |
| **B. As A, plus one fix issue when the gap stays over 90 s for 15 minutes** | mixed | good | good | mixed |
| C. Total seconds only | good | mixed | poor | good |

Rejected:
- A leaves a slow loop unseen until a page is late.
- C says that a tick is slow but not where.

## Routine choices

- **Q3 (A only):** each worker's state is answered from the worker list the tick already read (`gate.orca_rows`). Orca is asked again (`worker-show`) only for a worker missing from that list, or one whose row lacks a field the state needs.

  Not taken:
  - checking up to 4 tasks at a time (Q3 B);
  - one GitHub query for every repo's issues (Q3 C);
  - counting a task held on an unreachable machine as quiet (Q3 D).

  The Q5 timings decide whether B or C comes next: the condition is a timed tick still over 45 s on the Mac.

## Verified facts

- `dispatcher/host.py` `loop` runs these in order: bind_runs, tick, mail, housekeeping when due, write the beat, `time.sleep(every)`, `update_code`. So the gap is the work time plus 60 s.
- The tick's page keeper (`keep_pages`) runs after the tick line is written. It makes a 3 s probe per page, serves a dead page again (up to 30 s on the Mac, 45 s over ssh), and needs only `askpage.waiting_file(state)` and the open task ids.
- A full dry-run pass measured on brother-vm (7 Dec, 59 tasks, `~/tmp/774/tick.prof`) took 121 s of wall time and 24 s of CPU, waiting on 202 subprocesses one after another:

  | Part | Seconds | Calls |
  | --- | ---: | --- |
  | issues | 22.7 | 9 full `gh issue list` |
  | worker rows and PR heads | 1.7 | |
  | tasks | 63.9 | 70 `gh`, plus 103 `orca worker-show` at 18.7 s |
  | wt-cap | 31.4 | |

- `workers.status` makes one `orca orchestration worker-show` per worker, and follows `handedOnTo` to the newest dispatch.
- The owner's Mac showed ticks at 10:16:09, 10:18:54, 10:21:58 and 10:27:29 on 7 Dec. Page #765 was down from 10:21:29 to 10:26:55.
- The Mac's own `wakeups.jsonl` could not be read from brother-vm, so this grill had no per-part numbers from the Mac.

## Interfaces and seams

```python
# dispatcher/host.py
EVERY = 60            # seconds between tick starts (fixed rate)
REST = 15             # seconds of rest after a tick that ran over EVERY
KEEP_EVERY = 30       # seconds between page keeper passes

def next_start(started: float, ended: float, every: int = EVERY, rest: int = REST) -> float:
    """When the next tick starts: started + every, or ended + rest when the tick ran over. Pure, tested with numbers."""

def spawn_once(name: str, state: Path, argv: list) -> bool:
    """Start `argv` as a detached child (start_new_session, output appended to <state>/<name>.log) unless the previous one still holds
    <state>/<name>.lock (a non-blocking flock the child takes). True when started. Never waits for it."""

def loop(config, state, tick, every=EVERY, rounds=0, mail=None, housekeeping_argv=None, housekeeping_every=HOUSEKEEPING_EVERY,
         keeper_argv=None, keep_every=KEEP_EVERY, failing=None, clock=time.time, sleep=time.sleep, restart=None) -> int:
    """Each round: bind_runs, tick (timed), mail; spawn_once('housekeeping', ...) when due; spawn_once('page-keeper', ...) every keep_every
    seconds, also while waiting for the next start; beat; sleep until next_start(); update_code."""
```

```text
bin/dispatch housekeeping        # one housekeeping pass, holding <state>/housekeeping.lock (what loop spawns)
bin/dispatch keep-pages          # one page keeper pass from the waiting list and the open task ids, holding <state>/page-keeper.lock
```

- `keep-pages` needs the open task ids without reading GitHub. The tick writes them next to the waiting list (`askpage.write_waiting` gains `open_tasks`). The tick no longer calls `keep_pages`.
- A one-off `dispatch tick` (launchd, `tick_now`) keeps calling housekeeping inline as today. Only the loop spawns.

```python
# bin/dispatch tick: phase timing
class Phases:                     # dispatcher/gate.py
    def part(self, name: str): ...   # context manager adding seconds under `name`
    def task(self, task_id: str, seconds: float): ...   # kept when >= 2 s
    def row(self) -> dict: ...       # {'parts': {...}, 'slow_tasks': {...}, 'seconds': total}
# the existing tick line gains: seconds, parts, slow_tasks, gap (since the previous tick line's start)
gate.log(state, 'tick', **counts, full=full, woke=woke, started=t0, seconds=..., parts=..., slow_tasks=..., gap=...)
```

```python
# dispatcher/workers.py
def status_from_rows(ref: WorkerRef, rows: Optional[list]) -> Optional[Status]:
    """The worker's Status from the tick's worker-list rows: the row whose dispatchId is ref.dispatch, following handedOnTo through the
    rows. None when the row is missing or lacks liveness/stage/state, and then the caller falls back to status_or_gone (worker-show)."""
```

The tick passes `rows` to every place that calls `status_or_gone` for a task's worker today. A module-level cache for the tick is acceptable; it is cleared at the start of each tick, as `reach.forget()` is.

```python
# dispatcher/fixes.py
def slow_loop(part: str) -> Failure:
    return Failure('slow-tick', part, False, True, f'the fast tick gap stayed over 90 s for 15 minutes; slowest part: {part}')
# The loop checks the last 15 minutes of tick lines after each tick. When every gap is over 90 s, it files once through the existing
# failed()/fixes.file path (deduped by signature, the `slow-tick:<part>` key).
```

`dispatch stats` gains a "slowest parts (last 24 h)" section: for each part, its median and its worst seconds, plus the gap's median and worst.

## Test plan

TDD where it can:
- `tests/test_host_loop.py` (or the existing host tests):
  - `next_start` for a tick that fits (starts at +60) and one that overran (ends at +75, so the next starts at +90).
  - A loop of 3 rounds with a fake clock and sleep: housekeeping is spawned once (`spawn_once` faked), the keeper every 30 s even inside the wait, and no sleep of 60 s after the work.
- `spawn_once` with real `flock`: a second spawn while the first child holds the lock returns False, and one after it exits returns True.
- `workers.status_from_rows`: a row present returns the same Status that worker-show's JSON would give for the same fields; `handedOnTo` is followed through the rows; a missing row returns None. A tick test asserts that no `worker-show` call is made when every worker is in the rows (count the fake orca calls).
- `Phases` and the tick line:
  - a fake tick records the issues, rows, fold, tasks and waiting parts;
  - a task over 2 s lands in `slow_tasks`;
  - `gap` is the difference between two `started` values.
- Slow-loop filing: 15 minutes of tick lines with gaps over 90 s file one fix issue whose signature names the slowest part. One gap of 60 s inside the window files nothing, and the same signature twice files once.
- `dispatch keep-pages` reads the waiting list and the open task ids from files and calls `pagekeeper.keep`. The tick no longer calls it (a test asserts this).
- `python3 tests/run_all.py` green.

Verification: there is no user-level verification run, because no screen changes. There is no formal model either: the concurrency is two independent child processes, each guarded by its own non-blocking flock, and the tests above cover that with a real flock. The schedule is a pure function tested with numbers. After the merge, the live check is on the Mac: in 24 hours of tick lines in `wakeups.jsonl`, the median gap is 60 to 65 s and at least 95% of gaps are under 90 s. `dispatch stats` shows this, and the implementor's review page quotes it once the loop has run on the new code for an hour.

## Out of scope

- Checking tasks in parallel (Q3 B) and one GitHub query for every repo's issues (Q3 C). They come next only if the timed tick is still over 45 s on the Mac.
- Counting held tasks as quiet (Q3 D).
- Changing what housekeeping does, its 10-minute period, or the 15-minute full pass of the change gate.
- The launchd agent and `ensure-loop` (unchanged; they keep the loop alive).

## Risks

- Housekeeping running beside a tick: both read and write under `<state>`, so files must keep being written atomically (`gate.save` already replaces atomically) and each must keep its own lock.
- A worker-list row may lack a field that `worker-show` has, such as `contextTokens` or `finishedAt`, which the warm rule (ADR 0014) needs. The fallback to `worker-show` covers this, and the implementor checks the fields on the Mac's real rows first.
- The process sweep (ADR 0035, processes contained per worker): the housekeeping and page keeper children run in a new session, so they must be named on the sweep's allow-list in `dispatcher.yaml` next to the dispatcher loop, or be started in the loop's process group. The implementor checks which one the sweep code reads and adds a test.
- A tick every 60 s makes more GitHub calls than one every 2 to 3 minutes did. The light issue list and the change gate keep most ticks cheap, and the 15 s rest caps a slow hour.

## Deferred

None.

## Open threads

None.
