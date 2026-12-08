# ADR 0036: A replayed build runs as a real Orca worker, judged by the merged PR's tests and an Opus judge

Status: accepted in the design session of software-factory#677 (owner, 7 Dec 2026, grill round 1). Round 2 (how the worker is held
off the real issue and PR, its Run, the cap) is recorded in `docs/replay-worker-runs-design.md`.

## Context

Part 1 (#661, PR #678) replays the factory's cheap decisions (routing, screen guesses) at two pinned commits. A change to the
implementor's brief, model or role had no replay: nothing showed whether a past build would still come out right.

## Decision

1. **A build case runs as a real Orca worker** (`worker-start` with the brief, model and effort of the pinned factory commit, its
   worktree based at the past task's base commit), not headless Pi. The owner picked B over the recommended headless run
   (7 Dec 2026), so Orca's start, brief delivery and messages are part of what is replayed.
2. **Judged by tests first, then a judge**: the merged PR's test files are copied onto the result; its red-then-green tests must
   pass and nothing new may fail; then an Opus judge reads the issue and both diffs and gives spec fit 0 to 1. Right means tests
   pass and fit >= 0.7.
3. **Started by the dispatcher in the background** when a software-factory PR changes the built implementor brief, model or role
   (the brief text differs between base and head, not merely the file). It never blocks a merge.
4. **A replay call with no answer is skipped**, never scored and never cached, through one shared scorer every replay judge uses
   (#681).

## Rejected

- Headless Pi in a throwaway clone (recommended): cheaper to contain, but it does not replay Orca's own start and messages.
- Comparing brief texts with a model: no run, a rough signal only.
- Tests only (SWE-bench): misses spec fit (docs, brief lines). Judge only: no hard signal.
- On demand only, or nightly: the owner would have to ask, or results land after the merge.
