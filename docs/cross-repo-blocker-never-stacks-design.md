# A blocker in another repo never stacks (sf#895)

Issue: ThangVuNguyenViet/software-factory#895, "Fix: a dispatcher tick raised". software-factory work: the design session answered its own grill (owner, 8 Dec 2026, GOD memory e158; `dispatcher/selfrun.py`).

## What broke

The dispatcher started the build of baron#231 with `worker-start --base-branch origin/ThangVuNguyenViet/software-factory-782-build`. That branch lives in software-factory, not in baron, so Orca could not refresh it from baron's origin and the start failed (`worktree_create: Could not refresh base ref`). The failure surfaced as a tick that raised.

baron#231 says "Blocked by ThangVuNguyenViet/software-factory#782". sf#782 was a factory task at the merge gate with an open PR (#794). `stack.plan` treated it like any ready blocker and returned a stack on its branch. ADR 0028 already says the opposite: "A blocker in another repo, or one that is not a factory task yet, holds the ticket until it closes." The code only kept that rule for a blocker that was not a factory task.

A second fault keeps it broken: `stack-on` and `stack-base` were written to the task before the start. The build-start path re-plans only when `stack-on` is empty, so every later tick reused the dead base and failed the same way. sf#782 is now closed, yet baron#231 still carries `stack-base` and would never start.

Reproduced with `stack.plan` on a baron task blocked by a software-factory task at `merge-gate` with an open PR. It returns `Plan(kind='stack', branch='o/software-factory-782-build')`.

## The fix

1. `stack.plan`: a blocker whose repo is not the task's repo is never a stack base. While it is open, the plan is `wait` with the line "blocked by <ref> in another repo: starts when it closes". When it is closed it counts as done, like today. Repo names compare case-insensitively.
2. Build start re-plans whenever the task has no PR yet, even when `stack-on` is set. When the new plan is `main` or `wait`, it clears `stack-on`, `stack-base`, `stack-base-head` and `stack-base-pr` (record_artifacts with None). When the plan is `stack`, it rewrites them. This heals baron#231 on the next tick: sf#782 is closed, so it starts from main.
3. `link_prose`'s mid-build stack (bin/dispatch, "the blocker of a running build became ready") goes through the same `stack.plan`, so it inherits rule 1 with no change of its own.

## Constraints

None.

## Test plan

In `tests/test_dispatch_stack.py`:

- A task blocked by an open factory task in another repo, at `merge-gate` with an open PR, gets `wait`, never `stack`. This is the regression test for baron#231 and fails on main today.
- The same blocker closed gives `main`.
- A same-repo blocker at `merge-gate` still stacks, so ADR 0028 is unchanged within a repo.
- Repo names that differ only in case are the same repo.
- A build start for a task that has stale `stack-base` artifacts and no PR, whose blocker is now closed, clears the four stack artifacts, and `workers.start` gets no `--base-branch`.

Run `python3 tests/run_all.py`.

Verification: no user-level verification run, because no flow a user sees changes. No formal model, because this is one guard in a planning function and its edge cases are covered by the unit tests above.

## Out of scope

- Turning a failed worker start into a refused-start record instead of a raise. The tick-error fix path (`dispatcher/fixes.py`) already files it, and the base fix removes the cause.
- Stacking across repos. A PR cannot have a base branch from another repository.

## Decisions (the agent's own answers, software-factory work, owner 8 Dec 2026)

- Q: A cross-repo blocker that is ready: wait for it to close, or start from main at once? A: wait until it closes, as ADR 0028 already says.
- Q: Clear the stale stack artifacts, or only stop writing new ones? A: clear them on each build start without a PR, so tasks already stuck heal themselves.
