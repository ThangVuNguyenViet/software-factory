---- MODULE MergeGate ----
EXTENDS Naturals
\* outside: bin/dispatch#stack_upkeep - stacked PRs follow their own base, not main
\* outside: bin/dispatch#trusted_merge - earned autonomy skips the page; the check still runs first
\* outside: bin/dispatch#updating_with_main - reads the hand-back so the held page's Send back and Hold go through; they leave by the lifecycle model's edges
\* GitHub's "not computed yet" (UNKNOWN) is a tick that changes nothing (a stutter): the task waits and the page does not open.
CONSTANT PROPOSED
\* Red: the name of the rule whose guard is taken out ("none" in the checked config). Each red/<Rule>.cfg sets it, and
\* tests/test_model_red_twins.py checks that TLC then reports that rule broken (ADR 0034: a rule no twin breaks proves nothing).
CONSTANT Red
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

\* owner, 7 Dec 2026: Merge is taken at any time, never pinned to a head, and stands through every update with main
\* handler: bin/dispatch#answer_review
OwnerMerge == phase \in {"waiting", "updating"} /\ ~approved /\ approved' = TRUE
    /\ UNCHANGED <<phase, conflict, ticked, moves, bad>>

\* handler: bin/dispatch#tick_task, bin/dispatch#merge_failed, bin/dispatch#hand_back_conflict
TryMerge == phase = "waiting" /\ (approved \/ Red = "MergedOnlyOnMerge")
    /\ phase' = (IF conflict THEN "updating" ELSE "merged")
    /\ bad' = (bad \/ (~PROPOSED /\ conflict))
    /\ UNCHANGED <<conflict, ticked, approved, moves>>

\* the build worker merges main and pushes
\* handler: bin/dispatch#start_pending
WorkerUpdates == phase = "updating" /\ phase' = "verifying" /\ conflict' = FALSE /\ ticked' = FALSE
    /\ UNCHANGED <<approved, moves, bad>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#keep_page, dispatcher/reviewsession.py#repin
Verified == phase = "verifying" /\ phase' = "waiting" /\ UNCHANGED <<conflict, ticked, approved, moves, bad>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ TickSeesConflict \/ OwnerMerge \/ TryMerge \/ WorkerUpdates \/ Verified \/ Done

Spec == Init /\ [][Next]_vars

\* bad: a merge was tried on a conflicting head (today.cfg models no pre-merge check, so it is tried and fails)
NoMergeTriedOnConflict == ~bad
\* only the owner's Merge merges, and it is never lost: approved never goes back to FALSE
MergedOnlyOnMerge == phase = "merged" => approved
====
