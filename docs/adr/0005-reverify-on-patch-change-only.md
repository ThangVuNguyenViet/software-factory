---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 1)
---

# Re-verify a PR only when its patch changes

A verifier, a fresh agent and never the author, checks a PR once its code is ready. It checks again only if the patch changes, not when the head moves because of a rebase or a conflict fix that leaves the patch the same. This keeps the owner's 4 Dec rule ("head moving IS NOT SOMETHING WE CARE") and borrows pstack's "verdict matches the patch that merges". The owner agreed on 4 Dec 2026.
