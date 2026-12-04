---
status: superseded for the primary thread by ADR 0019
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 2: "okay agree to all")
---

# Resume a worker only while it is warm or small

The dispatcher resumes a worker (after binding its Run, ADR 0004) when the worker is still live or finished less than an hour ago, or when its context is under about 50k tokens. Otherwise it starts a fresh session from the task ledger and the branch. Anthropic's prompt cache lasts 5 minutes by default and 1 hour at most, so resuming a cold 159k-token worker re-sends the whole context at the uncached price. This settles the open point in ADR 0004.

**Rejected:** always resuming, whatever the state of the cache.
