---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 1)
---

# A non-LLM dispatcher enforces the three owner gates

The owner's three gates (grill, prototype for UI work, review page before merge) are steps in the task ledger, and the dispatcher, which is plain code, refuses to move a task past one without a recorded approval. Asked "who enforces your 3 checkpoints", the owner answered "agree" (4 Dec 2026). This reverses the 3 Dec rule "the workflow scripts enforce nothing" for these three gates only. Other checks stay advice.

**Rejected:** keeping the gates as prose in SOUL.md. The 3–4 Dec transcripts show GOD skipping grill and prototype on items 166, 168, 57 and 48 under that model. Every system surveyed (Stripe blueprints, Symphony, Red Queen) puts the human gates in code or tracker states.
