# 0034. A machine whose Orca does not answer is waited out, never filed

Date: 2026-12-07. Decided by: the owner, on the sf#731 grill page (accepted "They wait").

## Question

When a machine's Orca runtime stops answering the Mac (`remote_runtime_unavailable`, `runtime_timeout`), what happens to the tasks whose
workers run there?

## Decision

They wait. The dispatcher marks the machine down for the tick, skips its tasks (no resume note, no fix issue, nothing new placed there),
writes one log line an hour, and after 30 minutes down puts one line on the owner's waiting list that clears itself when the machine
answers. The same holds for a machine whose ssh fails. A fix issue is for a failure in the factory's code, and an outage is not one.

## Why

On 6 Dec 2026 one 13-minute brother-vm outage filed 8 fix issues (#720 to #731) and three were folded into unrelated tasks. The workers
on the VM were never broken, only unreachable.

## Rejected

- Today's path (one note, then a fix issue per signature): spends a design session per outage and floods the fold step.
- Moving the tasks to the Mac with fresh sessions: throws away warm sessions that come back intact.

## Amended

7 Dec 2026, ADR 0041 (owner, sf#629 q8): the wait stays, and an outage that lasts over 30 minutes is filed once as an `outage` issue
(label `fix` and `outage`, never `step:grill`), so it starts no design session. A repeat within 24 hours of its close comments on it.
