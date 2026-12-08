---- MODULE Today ----
\* Today (sf#863): the Mac's own Orca stops running; every task's Orca call fails with runtime_unavailable.
EXTENDS Naturals
VARIABLES mac, noted, filed, ticks
vars == <<mac, noted, filed, ticks>>
MaxTicks == 3

Init == mac = "up" /\ noted = FALSE /\ filed = FALSE /\ ticks = 0

\* handler: dispatcher/workers.py#_orca
OrcaQuits == mac = "up" /\ mac' = "down" /\ UNCHANGED <<noted, filed, ticks>>
OrcaRuns == mac = "down" /\ mac' = "up" /\ UNCHANGED <<noted, filed, ticks>>

\* handler: bin/dispatch#tick
TickReadsFine == mac = "up" /\ ticks < MaxTicks /\ ticks' = ticks + 1 /\ UNCHANGED <<mac, noted, filed>>
\* handler: bin/dispatch#failed (transient tick error: note resumed-<digest> once)
TickNotesOnce == mac = "down" /\ ticks < MaxTicks /\ ~noted /\ noted' = TRUE /\ ticks' = ticks + 1 /\ UNCHANGED <<mac, filed>>
\* handler: bin/dispatch#failed, dispatcher/fixes.py#file
TickFilesFix == mac = "down" /\ ticks < MaxTicks /\ noted /\ filed' = TRUE /\ ticks' = ticks + 1 /\ UNCHANGED <<mac, noted>>

Done == ticks = MaxTicks /\ UNCHANGED vars
Next == OrcaQuits \/ OrcaRuns \/ TickReadsFine \/ TickNotesOnce \/ TickFilesFix \/ Done

\* The owner's rule (sf#731, extended to the Mac): Orca that does not run is waited out, never filed as a factory bug.
OutageNeverFiles == ~filed
====
