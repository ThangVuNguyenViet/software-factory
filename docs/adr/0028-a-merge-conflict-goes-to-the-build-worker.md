---
status: accepted
date: 2026-12-06
decided-by: owner (ask 1ddc51658b "Route to the worker"; grill round 1 of #634, 6 Dec 2026, Q1-Q4 accepted as recommended)
---

# A merge conflict goes to the build worker, once per head

When `bin/ship merge` refused a PR because main conflicts with its branch, `merge.run` raised a plain `MergeError`, the tick filed a tick-error Fix issue and retried the same head on the next tick. One carehub PR (#1185, carehub#1181) filed #631, #632, #635 and #636 this way, and the worker that owns the branch, the only one who can resolve it, was never told.

## Decision

1. `merge.run` raises `ConflictError` (a `MergeError`) for a conflict, from both merge paths: `bin/ship merge`'s "Not merged: main conflicts with <branch> in <files>" and `gh pr merge`'s "not mergeable" (files from `git merge-tree` when they can be read). The tick catches it and files no Fix issue.
2. **Once per head** (Q1): the tick sends the conflict to the build worker and records `conflict-sent: <head>` on the task; while the head is the same, later ticks only wait. A new head retries the merge, and a new conflict on it is sent again. Rejected: every tick (spam, the bug itself); once per task (a second conflict after a resolution would go unanswered).
3. **The dispatcher merges** (Q2): the worker merges origin/main into its branch, resolves, runs the tests and pushes; it never runs the merge command. The next tick merges the new head on the owner's existing Merge (fixing a conflict never needs the owner). Rejected: the worker merging, which races the tick and skips the ledger's finish, the review-session stop and after_merge.
4. **A gone worker gets a fresh session** (Q3): `workers.choose` decides as for any resume; a gone implementor is replaced by a fresh build session on the task's machine, briefed from the issue plus the conflict, and promoted like a cold primary. Rejected: filing a Fix issue when the worker is gone.

## In code

`dispatcher/merge.py` (`ConflictError`, `conflict_of`), `bin/dispatch` (`tick_task` Merge branch), `dispatcher/workers.py` (the conflict message), `libexec/ship-merge` (its text no longer tells the worker to run the merge). Design: `docs/merge-conflict-routing-design.md`.
