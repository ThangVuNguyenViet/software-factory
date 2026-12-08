# Dispatcher: a merge conflict must not raise the tick (#622, #633)

Cause: `bin/dispatch` calls `merge.run` in the Merge step with no handler. `bin/ship merge` exits non-zero on a real conflict, `merge.run` raises `MergeError`, the tick raises, a fix ticket is filed.

Decided (owner, 6 Dec 2026):
1. A real conflict goes to the PR's build worker (resume, else a fresh worker on the PR branch) with the files and ship's message; the task moves back to build and the new head is re-verified. No owner page.
2. No cap on conflict hand-backs (owner chose B over the recommended 2).
3. Merge step catches `MergeError`: conflict -> (1); head moved -> back to verify; anything else retries next tick, owner page after 3 failures. Each task's step is wrapped so one task's raise is logged and filed once as a fix, never stopping other tasks.

Tests: merge.run raising a conflict MergeError hands back instead of raising; a raise in one task does not stop the next task in the tick.
