---
status: accepted (build part superseded by ADR 0024)
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 5)
---

# One primary thread per task, kept open for the owner to dive into

Each task has one primary thread: one session that runs the grill, the spec, the prototype, the build, the Must-Fix fixes and the review page, in that order. The owner's reason (4 Dec 2026): "I want to deep dive into that session. Usually during grilling session, I either answer the question on the need me panel, or I just dive into that session and begin grilling."

So:
- The grill is run by the primary thread with `batch-grill-me`, not by a card alone. Each round is also posted as a card (ADR 0015).
- The owner can answer on the card or by typing in the session. Both count: an answer typed in the session is recorded on the task's issue by the thread, and the card's open questions are replaced.
- Every card names the session to open, so a dive-in is one click.
- Every later message about the task (gate answers, Send back, conflicts, CI failures) goes to that same thread, warm or cold. This replaces the 1-hour / 50k-token rule of ADR 0014 for the primary thread.
- Research and the independent review are the thread's children (a Pi subagent or a child Orca worker it starts), never separate tasks.
- Large work split by `/to-tickets`: each ticket is its own task with its own primary thread.

**Rejected:** a fresh session per step (today's GOD: item 32 has 4 or more dispatches); a fresh session once the thread is cold (ADR 0014), because the owner's history and context with the session matter more than the cache cost.
