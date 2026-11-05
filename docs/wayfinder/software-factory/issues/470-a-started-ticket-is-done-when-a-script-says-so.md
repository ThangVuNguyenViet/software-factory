Status: ready-for-agent
Type: task
Labels:
Parent: ../map.md
Blocked by: 469
Assignee:

# A Started Ticket Is Done When A Script Says So

## Why

Owner, 2026-11-05 ("agree"), from the same comparison (`/mnt/project-files/research/archon-aip-vs-ticket-loop-2026-11-05.md`): Archon ends a loop on `until_bash` (a command exits 0) and AIP checks a step's typed outputs, while our `start` task ends when the agent says `started`. A ticket that stops short of a review page looks the same as one that reached it.

## What changes

- `loop.yaml`'s `start` step gets `done_when:`, a script that checks the ticket reached the owner: a PR exists for its branch, the ship gate passed, and a `plans/reports/ship-*/request.json` names that PR.
- The session that runs `start` checks `done_when` before reporting a ticket done; a ticket that fails it is listed in `needs-review.md` as stuck, with the check that failed.

## Acceptance

- [ ] `test_loop.py` covers a ticket that passes `done_when` and one that fails it, and the stuck entry in the review list.
