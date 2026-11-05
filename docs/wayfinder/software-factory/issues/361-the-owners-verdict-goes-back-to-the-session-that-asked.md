# The Owner's Verdict Goes Back To The Session That Asked

Status: resolved
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee: pi

## What

At the ship hard stop the release agent marks its Orca card for review and waits in its own session, so the owner finds it in Orca's activity view and answers there. `ship` merges; `changes: <notes>` sends it back for at most two rework rounds. The approval names the commit it shows, and the merge refuses a branch that moved after it. The system review also shows API contracts, presentation state and how changed values flow, which the owner reviews instead of code.

## Acceptance

- [x] `scripts/ship/ship.mjs` owns every step with a rule: `pin`; `request-approval` writes `approval.md` with the commit it shows, opens it in Orca and sets the card to `in-review`; `record ship|changes` refuses a branch that moved after the owner looked and a third rework; `merge` merges only the approved commit and writes `Approved:` into the merge commit; `clean` deletes ship reports older than 30 days.
- [x] `scripts/ship/ship.test.mjs` runs it in a throwaway repository (`node --test scripts/ship/ship.test.mjs`, also in `repo-checks.yml`).
- [x] `plans/reports/ship-*/` is ignored by git; the README's Artifacts section says what stays in git.
- [x] `scripts/ship/README.md` hard stop and merge call the script; the verdict words are `ship` and `changes: <notes>`, or `changes: see approval.md` with the owner's edits as notes.
- [x] `system.md` (review workflow) adds graphs for API contracts, presentation state (ViewModels) and the flow of changed values when they changed.
- [x] AGENTS.md Ship rule names the verdict words and the Orca card.
- [x] This change itself is approved by the owner through the new hard stop.

## Answer

Owner approved 7a18428f1ff6 on 2026-10-29 with ship; merged as eb7fb3021 by ship.mjs merge. First run found that the agent must run inside the release worktree for the dashboard card and the approval page to sit together.
