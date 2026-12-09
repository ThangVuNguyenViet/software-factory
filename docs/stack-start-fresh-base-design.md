# sf#896: a stacked build starts on a fresh base (design doc, the spec)

A ticket blocked by an open PR keeps being built on that PR's branch (ADR 0028), but only after the dispatcher has had GitHub merge main
into that branch, so the stacked change is written against main's newest code and never meets a clash, after the owner's Merge, that
was already on main when its build started. The issue's second fix (a local merge of main by the dispatcher) is dropped: it exists as
GitHub's branch update (ADR 0035). The worker that sat a day on #795's hand-back gets its own ticket. Decision record: ADR 0045. Checked
model: `docs/models/stack-start/`. Facts: `docs/research/stack-without-file-overlap-896.md`.

Approved: owner, 8 Dec 2026, "Approve spec" on the grill page (Q4 A), constraint kept (Q5 A).

Size: small. One ticket (this issue, sf#896), built by one implementor. It is **blocked by sf#873** (PR #892, open): both change
`dispatcher/stack.py`'s upkeep, and this ticket reuses the base-takes-main function #892 adds. One more ticket is filed for Q3.

## Terms

- **Stacked build**: the build of a ticket blocked by an open PR; it starts from that PR's branch and its PR sits on it (ADR 0028).
  Avoid: chained build.
- **Fresh base**: a blocker's branch that has every change main had at the moment the stacked build starts. Avoid: rebased base.

## Why

From the issue: "#698 (PR #795) was built stacked on #697's open PR #781 only because its issue said 'Blocked by #697' ... After #781
merged the owner clicked Merge on #795, GitHub could not update the branch ... #795 merged 8 Dec 09:57, about 29 h after the owner's first
Merge." The design session found the clash was real and caused by the stale base (research finding 1), not by stacking without a shared
file as the issue thought.

## Locked decisions

### Q1. When a ticket waits on an open PR, its build starts from the blocker's branch brought up to date with main

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Keep stacking, on a fresh base** | good | good | mixed | good |
| B. Edge kind at filing ("builds on" / "after") | mixed | good | mixed | good |
| C. Stack only when the blocker's PR changes a file the issue names | mixed | poor | poor | good |

**Decided: A** (owner, 8 Dec 2026, accepted on the grill page). Right before a stacked build starts, the dispatcher asks GitHub to merge
main into the blocker's branch and starts the build only when that branch is not behind main. A clash there goes to the blocker's
implementor as any conflict; the stacked build waits for it.

- B lost: not needed to stop this failure; pick it later if runtime-only waits turn out common and fresh-base stacks still clash.
- C lost: guesses from issue text; sf#802 needs a file its blocker adds without sharing a file, and #698's text names "sf-install".

## Routine choices

- **Q2 A**: drop the issue's second fix (local `git merge` of main before the Merge page); add one replay test of #795: a real clash
  still goes to the implementor, a clean update never does.
- **Q3 A**: a separate ticket: find why the handed-back brother-vm worker (`ctx_48cce0916fb0`) sat ~24 h, and give a hand-back with no new
  commit after a few hours a nudge, then a fresh implementor. Filed after approval with `--parent 896 --blocked-by none`.

## Verified facts

See `docs/research/stack-without-file-overlap-896.md` (timeline, merge-tree replays, the three measured stacks, what PR #892 covers).
Look-wider check (the issue's list): hot-file stacks (ADR 0035) stack only on a shared file by construction; prose-linked edges (ADR 0030)
and "Blocked by" sections go through the same `stack.plan`, so the fresh-base rule covers them all; no brief needs to change, because a
"Blocked by" for a runtime-only dependency now costs only a wait for the blocker to be ready, never a stale base.

## Interfaces and seams

```python
# dispatcher/stack.py
def plan(task, tasks, gh) -> Plan:
    """Unchanged for 'main' and 'wait'. A 'stack' answer now needs a fresh base: when the blocker's branch is behind main the
    answer is Plan('wait', 'its base <id> (PR #n) is taking main first' | '... clashes with main: its implementor resolves it'),
    after asking GitHub to update it once per main head (base_takes_main from sf#873 / PR #892, same mark artifact)."""

def fresh(repo: str, base_pr, got: dict, gh) -> str:
    """'fresh' (behind_by 0) | 'updating' (update asked, or asked this main head and not landed) | 'conflict' | 'unknown'."""
```

```python
# bin/dispatch: both callers of stack.plan (a new build start; a running build told to stack) already treat 'wait' as "not yet";
# a 'conflict' answer on the base's own task is the existing hand-back (hand_back_conflict), at most once per base head.
```

The base's update reuses `merge.update_branch` / #892's `base_takes_main` and its `stack-base-main` mark; no new GitHub call kind.

## Test plan

- `tests/test_dispatch_stack.py`:
  - a ready blocker whose branch is behind main: `plan` answers wait and GitHub's update is asked once for that main head; the next
    tick with the branch even with main answers stack with the new head.
  - the update says the merge conflicts: `plan` waits naming the clash, and the base's task goes back to its implementor once.
  - a ready blocker already even with main: stack at once, no update call (today's behaviour kept).
  - **#795 replay**: #698's stack on #781 at the 7 Dec 04:45 state (base behind main by #736) waits, updates, then stacks on the fresh
    head; no hand-back at the merge gate.
- `tests/test_dispatch_merge.py`: **#795 merge-gate replay** (Q2 A): GitHub's update answers "merge conflicts" -> hand-back to build;
  GitHub's update succeeds -> no hand-back, the PR stays at the gate.
- Formal model (`tests/test_stack_start_model.py`): run TLC on `docs/models/stack-start/` (today breaks the rule, proposed holds) and
  replay each path of `paths.json` against `stack.plan` with fake GitHub reads.

## Verification

A formal model, no user-level run: this is a state flow with a costly failure (an owner's Merge undone by a hand-back) and no screen.
The implementor keeps `StackStart.tla` beside the code, names handlers, runs the `handlers` check and replays the paths as tests.

## Out of scope

- An edge kind at filing (Q1 B).
- Why a handed-back worker sat a day, and the nudge (Q3: its own ticket).
- Anything sf#873 / PR #892 already does (upkeep of an existing stacked PR, scope-bleed checks).

## Constraints

- The blocker's branch is updated with main at most once per main head per blocker (the limit sf#873 keeps): owner, 8 Dec 2026, "Keep the line" (sf#896 Q5 A).
- A stacked build waits while its blocker's branch clashes with main; the blocker's implementor resolves it: owner, 8 Dec 2026, Q1 A.

## Risks

- A blocker whose branch clashes with main now holds its stacked build until its implementor fixes it (a wait moved earlier, instead of a
  hand-back after the owner's Merge).
- GitHub's update is asynchronous: a tick may read the old head; `plan` waits one tick more, as ADR 0035 does.

## Deferred

None.

## Open threads

None.
