---- MODULE Proposed ----
\* Proposed (sf#863): Orca on the Mac not running is an outage of the whole tick: every task waits, nothing files;
\* after 10 minutes the dispatcher reopens Orca once in the background; after 30 minutes one waiting-list line.
EXTENDS Naturals
VARIABLES mac, minutes, reopens, line, filed
vars == <<mac, minutes, reopens, line, filed>>
ReopenAfter == 1   \* ticks of 10 minutes
Notice == 3        \* 30 minutes
MaxMin == 4

Init == mac = "up" /\ minutes = 0 /\ reopens = 0 /\ line = FALSE /\ filed = FALSE

\* handler: dispatcher/workers.py#_orca, dispatcher/reach.py#mark_down
OrcaQuits == mac = "up" /\ mac' = "down" /\ minutes' = 0 /\ reopens' = 0 /\ UNCHANGED <<line, filed>>
\* handler: dispatcher/reach.py#back_up, bin/dispatch#outage_lines
OrcaRuns == mac = "down" /\ mac' = "up" /\ line' = FALSE /\ minutes' = 0 /\ UNCHANGED <<reopens, filed>>

\* handler: bin/dispatch#tick, dispatcher/reach.py#outages
TickWaits == mac = "down" /\ minutes < MaxMin /\ minutes' = minutes + 1
             /\ line' = (minutes + 1 >= Notice) /\ UNCHANGED <<mac, reopens, filed>>
\* handler: bin/dispatch#tick (open -g -a Orca, once per outage)
TickReopens == mac = "down" /\ minutes >= ReopenAfter /\ reopens = 0 /\ reopens' = 1
               /\ (mac' = "up" \/ mac' = "down") /\ line' = (line /\ mac' = "down")
               /\ UNCHANGED <<filed>> /\ minutes' = IF mac' = "up" THEN 0 ELSE minutes

Done == mac = "down" /\ minutes = MaxMin /\ reopens = 1 /\ UNCHANGED vars
Next == OrcaQuits \/ OrcaRuns \/ TickWaits \/ TickReopens \/ Done

OutageNeverFiles == ~filed
OwnerHearsAfterNotice == (mac = "down" /\ minutes >= Notice) => line
LineOnlyWhileDown == line => mac = "down"
ReopenOncePerOutage == reopens <= 1
====
