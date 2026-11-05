Status: in-review
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Ticket Loop Is A Procedure, Not A Prose Rule

## Why

Owner, 2026-11-05: the work should be a loop that picks up tickets and resolves them by itself, so there is always a list waiting for their review, and the rule saying so belongs in workflow-as-code, not in a memory note ("Your workflow is now saved as the standing rule").

## What changes

- `.claude/skills/ticket-loop/loop.yaml` maps each event (ship, merge, ci, thread-done) to scripted steps that `scripts/run_loop.py` runs with no model (owner, 2026-11-05: deterministic, YAML, event-driven). The steps: `sweep` (script) finds `ready-for-agent` tickets whose blockers are resolved, or built and waiting on the owner so the next one stacks on that branch, within three agents at once (live worktrees, not stale `claimed` lines); `dispatch` turns the queue into agent tasks in `dispatch.json`; only those need a model: `start` takes each ticket through `ship-review`, and with an empty queue `propose` runs saved research, Wayfinder, one batch Grilme, spec and tickets; `list` writes `plans/reports/loop/needs-review.md`, the owner's one list.
- The ship event: `scripts/ship/verdict-server.py` runs the sweep after a merge and tells the session to run the loop; `ship-review`'s merge step says the same for a reply-driven merge.
- Triggers that are not a ship: a PR's CI wakes its subscribed thread, and a thread that finishes wakes it too. There is no timer (owner, 2026-11-05: everything is event-driven).
- The owner is interrupted only for the batch Grilme, the ship page, a permission, or a live proof, canary, deploy or login.
- `AGENTS.md` and the project memory note point at `loop.yaml` instead of restating the rule.

## Acceptance

- [x] The sweep, the stacking and the review list are tested by `.claude/skills/ticket-loop/scripts/test_loop.py`, which also checks the procedure's graph.
- [x] A sweep of the repository's tickets queues real tickets within the room for agents.
- [ ] The owner sees the loop start a ticket after a merge. This PR is the first.
