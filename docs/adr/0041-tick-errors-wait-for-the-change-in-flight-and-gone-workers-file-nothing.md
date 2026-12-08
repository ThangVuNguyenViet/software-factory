---
status: accepted
date: 2026-12-07
decided-by: owner (grill #837, round 1, 7 Dec 2026: accepted Q1 A, Q3 A, Q4 A)
---

# A tick error waits for the change already in flight; a gone worker files nothing

Every tick error filed a fix issue as soon as it repeated (`dispatcher/fixes.py`, #560). On 4 Dec that built a dead fix: #647 (a path in #646's title made a card refuse and the tick raise) was built and merged as PR #651 while #646 itself was deleting the cards (91a5260); #643 and #623 went the same way. The task an error names is often not the one changing the code: #843 and #844 named carehub tasks while the failing code is software-factory's.

**Decision (Q1, A).** A tick error is held, not filed, while an open software-factory PR, or one merged but not yet loaded by the running dispatcher (`host.running_code`, #654), changes a file named in the error's traceback. An error with no file in it (an Orca message) is held only while the task it names is a factory task in build. The hold is recorded beside `filed.json` in the dispatcher's state.

**Decision (Q3, A).** "The workspace ... was removed; start a new worker" and `run_not_found` on a resume or a send mean the worker is gone, exactly as the status read already treats "not found": the task's worker is replaced by a fresh session briefed from the issue (ADR 0023), logged once, no fix issue. Each replacement is counted in the weekly report so Orca losing runs stays visible. `stable_pane_required` (#807) is a different cause and keeps its own issue.

**Decision (Q4, A).** One shown-title helper is used everywhere a task title reaches a page or a worker message, and one parametrised test runs a tick with titles holding a path, a hash, a bare #N and 200 characters and asserts it completes. No Result type: the raising format checks are already gone (#646), and `dispatch status` already falls back to a plain block.

**Rejected.** Holding on the named task's step alone (the issue's wording): it misses errors that name a product task while factory code fails. Filing at once and letting the fix's design session check: a grill round per dead error. A weekly cap per Orca error code for gone workers: it tracks routine worker loss as a bug.

**Checked.** A TLA+ model (`models/tickfix/TickFix.tla`) holds both rules with the hold and its cap: no fix issue for code that is going away, and no endless hold; today's flow breaks the first in one step, and the hold without a cap breaks the second.
