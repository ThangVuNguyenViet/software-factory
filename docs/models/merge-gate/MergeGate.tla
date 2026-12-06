---- MODULE MergeGate ----
EXTENDS Naturals
\* outside: bin/dispatch#stack_upkeep - stacked PRs follow their own base, not main
\* outside: bin/dispatch#trusted_merge - earned autonomy skips the page; the check still runs first
\* outside: bin/dispatch#updating_with_main - reads the hand-back so the held page's Send back and Hold go through; they leave by the lifecycle model's edges
\* GitHub's "not computed yet" (UNKNOWN) is a tick that changes nothing (a stutter): the task waits and the page does not open.
CONSTANT PROPOSED
VARIABLES phase, conflict, ticked, approved, moves, bad
vars == <<phase, conflict, ticked, approved, moves, bad>>

Init == phase = "verifying" /\ conflict = FALSE /\ ticked = FALSE /\ approved = FALSE /\ moves = 0 /\ bad = FALSE

\* another PR merges into main
\* handler: dispatcher/merge.py#run
MainMoves == phase \in {"verifying", "waiting"} /\ moves < 2 /\ ~conflict
    /\ conflict' = TRUE /\ ticked' = FALSE /\ moves' = moves + 1
    /\ UNCHANGED <<phase, approved, bad>>

\* handler: bin/dispatch#pre_merge_check, bin/dispatch#hand_back_conflict, dispatcher/merge.py#mergeable, dispatcher/reviewsession.py#hold
\* (today: a tick reads nothing about main, so the conflict stays unseen until the merge runs)
TickSeesConflict == phase = "waiting" /\ conflict /\ ~ticked /\ ticked' = TRUE
    /\ phase' = (IF PROPOSED THEN "updating" ELSE phase)
    /\ UNCHANGED <<conflict, approved, moves, bad>>

\* handler: bin/dispatch#answer_review
OwnerMerge == phase = "waiting" /\ ~approved /\ approved' = TRUE /\ bad' = (bad \/ (conflict /\ ticked))
    /\ UNCHANGED <<phase, conflict, ticked, moves>>

\* handler: bin/dispatch#tick_task, bin/dispatch#merge_failed, bin/dispatch#hand_back_conflict
TryMerge == phase = "waiting" /\ approved
    /\ phase' = (IF conflict THEN "updating" ELSE "merged")
    /\ UNCHANGED <<conflict, ticked, approved, moves, bad>>

\* the build worker merges main and pushes
\* handler: bin/dispatch#start_pending
WorkerUpdates == phase = "updating" /\ phase' = "verifying" /\ conflict' = FALSE /\ ticked' = FALSE
    /\ UNCHANGED <<approved, moves, bad>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#keep_page, dispatcher/reviewsession.py#repin
Verified == phase = "verifying" /\ phase' = "waiting" /\ UNCHANGED <<conflict, ticked, approved, moves, bad>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ TickSeesConflict \/ OwnerMerge \/ TryMerge \/ WorkerUpdates \/ Verified \/ Done

Spec == Init /\ [][Next]_vars

NoMergeClickOnKnownConflict == ~bad
====
