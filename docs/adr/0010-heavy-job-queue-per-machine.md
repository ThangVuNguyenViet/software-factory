---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 2: "okay agree to all")
---

# Each machine queues its heavy jobs

Builds, test suites and browser checks go through a lock-file queue on each machine, one or two at a time, at low priority (nice 10), the way cpu-memory-guard (agenciaRSE) does. A crashed job frees its slot because the slots are OS file locks.
