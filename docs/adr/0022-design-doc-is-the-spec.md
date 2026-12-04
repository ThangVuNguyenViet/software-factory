---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 8: "agree on your recommendation")
---

# The design session's doc is the spec; /to-tickets only for large work

The owner asked: "can we just start implementing after the grilling + the visual round? why do we need to-spec & to-tickets?" (4 Dec 2026).

- The design session's last step writes the design doc with three more sections: interfaces and seams, the test plan, and out of scope. That doc is the spec the owner approves in the final round (ADR 0021). `/to-spec` is no longer called as a separate step.
- Small and medium work goes straight to the build in the same primary thread.
- The primary thread judges whether the work is large, and says so with its reason in the final round. Large work shows the ticket breakdown there; approving it files the tickets (`/to-tickets`), one primary thread each. The owner can pick Change to overrule the size.

**Rejected:** keeping `/to-spec` as its own pass; dropping `/to-tickets` (large work would run serially in one thread whose context grows past the point where it works well).
