---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 2: "okay agree to all")
---

# Place a new task on the machine with more room, then keep it there

The dispatcher places a new task on whichever machine (Mac or brother-vm) has more room by the capacity check, with a limit on parallel workers per machine. Once its build starts, the task's later steps stay on that machine, so its worktree and warm workers stay where it is. Pinned jobs always go to the Mac. This puts ADR 0003 ("work has to be shared between the 2 machines") into practice.

**Rejected:** splitting by role (the Mac grills and prototypes, the VM builds and verifies); splitting by project.
