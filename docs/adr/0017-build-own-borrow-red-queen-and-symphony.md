---
status: accepted
date: 2026-12-04
decided-by: owner (spec review, owner gate 2: "agree")
---

# Build our own dispatcher, borrowing Red Queen's gate config and Symphony's host pool

No ready-made product meets three of the owner's requirements together: the Mac and brother-vm shared by capacity, three owner gates including the prototype preview, and workers in Orca on Pi with no headless `claude -p`. Every runner found starts its own agent CLI. The comparison is in `docs/research/god-orchestrator-sota-261204.md`. We keep the spec (ADR 0007) and copy two designs into it: Red Queen's phases and human gates declared in YAML, and Symphony's SSH worker-host pool with a per-host cap (SPEC Appendix A). A one-hour Red Queen spike comes before ticket 1.

The same review settled the timer: a plain launchd tick every 10 minutes, with no model call, is allowed. The 3 Dec "no polling" rule is about agent turns and token cost.

**Rejected:** forking Red Queen (a fork to maintain, and its own dashboard next to Orca's cards); using Red Queen as it is (breaks the no-`claude -p` and workers-in-Orca rules).
