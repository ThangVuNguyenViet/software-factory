---- MODULE Proposed ----
\* Proposed (sf#731): a machine whose Orca does not answer is down for the tick; its tasks wait; after 30 minutes one waiting-list line.
EXTENDS Naturals
VARIABLES vm, minutes, line, filed, placed
vars == <<vm, minutes, line, filed, placed>>
Notice == 2      \* ticks of 15 minutes: 2 = 30 minutes
MaxMin == 3

Init == vm = "up" /\ minutes = 0 /\ line = FALSE /\ filed = FALSE /\ placed = FALSE

\* handler: dispatcher/workers.py#_orca
OrcaGoesDown == vm = "up" /\ vm' = "down" /\ minutes' = 0 /\ UNCHANGED <<line, filed, placed>>
\* handler: dispatcher/reach.py#orca_down
OrcaComesBack == vm = "down" /\ vm' = "up" /\ line' = FALSE /\ minutes' = 0 /\ UNCHANGED <<filed, placed>>

\* handler: bin/dispatch#tick (task on a down machine waits)
TickWaits == vm = "down" /\ minutes < MaxMin /\ minutes' = minutes + 1
             /\ line' = (minutes + 1 >= Notice) /\ UNCHANGED <<vm, filed, placed>>
\* handler: dispatcher/place.py#choose
PlaceWork == vm = "up" /\ placed' = TRUE /\ UNCHANGED <<vm, minutes, line, filed>>
Settle == placed /\ placed' = FALSE /\ UNCHANGED <<vm, minutes, line, filed>>

Done == vm = "down" /\ minutes = MaxMin /\ UNCHANGED vars

Next == OrcaGoesDown \/ OrcaComesBack \/ TickWaits \/ PlaceWork \/ Settle \/ Done

OutageNeverFiles == ~filed
NothingPlacedOnDown == ~(vm = "down" /\ placed' = TRUE)
OwnerHearsAfterNotice == (vm = "down" /\ minutes >= Notice) => line
LineOnlyWhileDown == line => vm = "down"
====
