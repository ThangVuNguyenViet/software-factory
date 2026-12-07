---- MODULE Today ----
\* outside: bin/dispatch#tick_now - a worker's own tick, same path as the loop's tick
EXTENDS Naturals
VARIABLES vm, noted, filed, ticks
vars == <<vm, noted, filed, ticks>>
MaxTicks == 3

Init == vm = "up" /\ noted = FALSE /\ filed = FALSE /\ ticks = 0

\* handler: dispatcher/workers.py#_orca
OrcaGoesDown == vm = "up" /\ vm' = "down" /\ UNCHANGED <<noted, filed, ticks>>
OrcaComesBack == vm = "down" /\ vm' = "up" /\ UNCHANGED <<noted, filed, ticks>>

\* handler: bin/dispatch#tick, workers.py#status
TickReadsFine == vm = "up" /\ ticks < MaxTicks /\ ticks' = ticks + 1 /\ UNCHANGED <<vm, noted, filed>>

\* handler: bin/dispatch#failed (transient: note resumed-<digest> once)
TickNotesOnce == vm = "down" /\ ticks < MaxTicks /\ ~noted /\ noted' = TRUE /\ ticks' = ticks + 1 /\ UNCHANGED <<vm, filed>>

\* handler: bin/dispatch#failed, dispatcher/fixes.py#file
TickFilesFix == vm = "down" /\ ticks < MaxTicks /\ noted /\ filed' = TRUE /\ ticks' = ticks + 1 /\ UNCHANGED <<vm, noted>>

Done == ticks = MaxTicks /\ UNCHANGED vars

Next == OrcaGoesDown \/ OrcaComesBack \/ TickReadsFine \/ TickNotesOnce \/ TickFilesFix \/ Done

\* The owner's rule: a machine whose Orca does not answer is waited on, never filed as a factory bug.
OutageNeverFiles == ~filed
====
