---- MODULE MergeGate ----
EXTENDS Naturals
\* outside: bin/dispatch#stack_upkeep - stacked PRs follow their own base, not main
\* outside: bin/dispatch#trusted_merge - earned autonomy skips the page; the check still runs first
CONSTANT PROPOSED
VARIABLES phase, conflict, ticked, approved, moves, bad
vars == <<phase, conflict, ticked, approved, moves, bad>>

Init == phase = "verifying" /\ conflict = FALSE /\ ticked = FALSE /\ approved = FALSE /\ moves = 0 /\ bad = FALSE

\* handler: dispatcher/merge.py#run (another PR merges into main)
MainMoves == phase \in {"verifying", "waiting"} /\ moves < 2 /\ ~conflict
    /\ conflict' = TRUE /\ ticked' = FALSE /\ moves' = moves + 1
    /\ UNCHANGED <<phase, approved, bad>>

\* handler: bin/dispatch#tick_task
TickSeesConflict == phase = "waiting" /\ conflict /\ ~ticked /\ ticked' = TRUE
    /\ phase' = (IF PROPOSED THEN "updating" ELSE phase)
    /\ UNCHANGED <<conflict, approved, moves, bad>>

\* handler: bin/dispatch#answer_review
OwnerMerge == phase = "waiting" /\ ~approved /\ approved' = TRUE /\ bad' = (bad \/ (conflict /\ ticked))
    /\ UNCHANGED <<phase, conflict, ticked, moves>>

\* handler: bin/dispatch#tick_task, bin/dispatch#merge_failed
TryMerge == phase = "waiting" /\ approved
    /\ phase' = (IF conflict THEN "updating" ELSE "merged")
    /\ UNCHANGED <<conflict, ticked, approved, moves, bad>>

\* handler: bin/dispatch#start_pending (the build worker merges main and pushes)
WorkerUpdates == phase = "updating" /\ phase' = "verifying" /\ conflict' = FALSE /\ ticked' = FALSE
    /\ UNCHANGED <<approved, moves, bad>>

\* handler: dispatcher/steps.py#next_action
Verified == phase = "verifying" /\ phase' = "waiting" /\ UNCHANGED <<conflict, ticked, approved, moves, bad>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ TickSeesConflict \/ OwnerMerge \/ TryMerge \/ WorkerUpdates \/ Verified \/ Done

Spec == Init /\ [][Next]_vars

NoMergeClickOnKnownConflict == ~bad
====
