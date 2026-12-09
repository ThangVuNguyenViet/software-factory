---
status: accepted
date: 2026-12-08
decided-by: owner (grill #897, round 1, 8 Dec 2026: accepted Q1 A and Q2 A; round 2: Q3 A, Q4 keep, Approve spec)
---

# The dispatcher binds only its own Run; a refused Run is healed once before a worker counts as gone

A design session on brother-vm that files a settled ticket (`dispatch file-change --settled`) was recorded with the Run number brother-vm's own Orca shows for it (`run_b8dc5ffe829e`) and with machine `local`; a recorded worker with no Run got the same number from `worker-show --environment brother-vm`. The Mac's Orca knows that worker only under the dispatcher Run (`run_9846c507a3d5`), so every tick's `run-use` failed with `run_not_found` and filed a fix issue (#843 on 7 Dec, #897 on 8 Dec); carehub#1270 waited at its prototype step from 7 Dec, and carehub#1279 to #1285 carried the same record.

**Decision (Q1, A).** The Run the dispatcher records and binds is the dispatcher Run for the worker's machine, from `dispatcher.yaml`, as it already is for every worker it starts. The machine is the one the Mac's Orca names for the worker (`server` in its record), or the machine the filing command runs on. A Run number another machine's Orca reports is never recorded or bound.

**Decision (Q2, A).** The eight carehub records were corrected by hand on 8 Dec (run `run_9846c507a3d5`, machine `brother-vm`). In code, a `run_not_found` on a bind is healed once: the tick re-reads the worker from the Mac's Orca, writes the corrected Run and machine to the issue's record and tries once more. A second refusal is a factory fault and files a fix issue; a worker the Mac's Orca does not know is a gone worker (ADR 0041).

**Rejected.** Asking the Mac's Orca for the Run on every resume (one more Orca call each time, for Runs other than the dispatcher Run that do not exist today). Binding brother-vm's number on brother-vm (Orca refuses a cross-machine bind, ADR 0004). Hand repair only (misses any record not checked) and code only (carehub#1270 would wait for the merge).

**Relation to ADR 0041 (Q3, A, accepted).** ADR 0041 Q3 reads `run_not_found` on a resume or send as a gone worker. This ADR narrows it: the heal runs first, so a session the Mac still knows keeps its thread instead of being replaced by a fresh one.
