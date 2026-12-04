---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 1)
---

# GitHub issues are the task ledger

Each task is a GitHub issue in its project's repo, and its step is a label (grill, prototype, build, verify, review, merge). Orca items mirror it. Orca numbers items separately on each machine, so a brother-vm worker cannot address a Mac item ("item numbers are this computer's"), and the ledger must be visible to both machines. The owner agreed on 4 Dec 2026.

**Rejected:** Orca items as the truth (per-machine numbers); Linear (planned for milestones, item 156, but not where tickets live today); a private SQLite file (lives on one machine only).
