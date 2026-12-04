---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 1)
---

# Build our own dispatcher to the Symphony spec, with Orca running workers

We write a small dispatcher that follows the OpenAI Symphony SPEC.md (one authoritative state, poll, reconcile, retry, handoff states), uses GitHub issues as its tracker and starts workers through Orca. Red Queen and the Symphony ports get a one-hour look first, to borrow from. The owner agreed on 4 Dec 2026.

**Rejected:** forking Red Queen (Jira/GitHub with Claude only); Gas Town (heavier, needs tmux and Dolt); patching GOD's queue.mjs again (about 15 patches in 26 hours).
