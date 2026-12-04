---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 2: "okay agree to all")
---

# The dispatcher runs on the Mac

The dispatcher runs on the Mac, where the Orca app and GOD live and where `--on brother-vm` already starts VM workers. Accepted cost: nothing moves while the Mac sleeps.

**Rejected:** running it on brother-vm (always on, but it would need a way to start Mac workers remotely, which is not confirmed).
