---- MODULE MergeGate ----
EXTENDS Naturals
\* outside: bin/dispatch#stack_upkeep - stacked PRs follow their own base, not main
\* outside: bin/dispatch#trusted_merge - earned autonomy skips the page; the check still runs first
\* outside: bin/dispatch#self_merge - software-factory work records approved:merge at a verified head with green checks; the check still runs first
\* outside: bin/dispatch#adopt_hand_merge - a PR merged by hand: the task follows it to done
\* outside: bin/dispatch#updating_with_main - reads the hand-back so the held page's Send back and Hold go through; they leave by the lifecycle model's edges
\* GitHub's "not computed yet" (UNKNOWN) is a tick that changes nothing (a stutter): the task waits and the page does not open.
\* One approved merge at a time per repo (ADR 0035) is a wait before TryMerge while another PR of the repo merges: a stutter here.
\* PROPOSED: the pre-merge check (ADR 0031). UPDATE: GitHub's branch update before the implementor (ADR 0035).
\* overlap: this PR's change and main's new commits touch the same lines (a real overlap); only GitHub's merge can tell.
\* conflict without overlap stands for what GitHub's update can fix: a branch refused as out of date, or a stale conflicting read.
CONSTANTS PROPOSED, UPDATE
\* Red: the name of the rule whose guard is taken out ("none" in the checked config). Each red/<Rule>.cfg sets it, and
\* tests/test_model_red_twins.py checks that TLC then reports that rule broken (ADR 0034: a rule no twin breaks proves nothing).
CONSTANT Red
VARIABLES phase, conflict, overlap, ticked, approved, moves, bad, wasted
vars == <<phase, conflict, overlap, ticked, approved, moves, bad, wasted>>

Init == phase = "verifying" /\ conflict = FALSE /\ overlap = FALSE /\ ticked = FALSE /\ approved = FALSE /\ moves = 0
    /\ bad = FALSE /\ wasted = FALSE

\* another PR merges into main; GitHub reports this PR conflicting or behind, with or without a real overlap
\* handler: dispatcher/merge.py#run
MainMoves == phase \in {"verifying", "waiting"} /\ moves < 2 /\ ~conflict
    /\ conflict' = TRUE /\ overlap' \in BOOLEAN /\ ticked' = FALSE /\ moves' = moves + 1
    /\ UNCHANGED <<phase, approved, bad, wasted>>

\* the PR goes back to its build worker; a hand-back without a real overlap is a wasted build round
Handback == phase' = "updating" /\ wasted' = (wasted \/ ~overlap)

\* GitHub merges main into the branch: the same change on a new head, no conflict; the PR stays at the merge gate
\* handler: bin/dispatch#try_branch_update, dispatcher/merge.py#update_branch
GitHubUpdates == UPDATE /\ phase = "waiting" /\ conflict /\ ~overlap
    /\ conflict' = FALSE /\ ticked' = FALSE
    /\ UNCHANGED <<phase, overlap, approved, moves, bad, wasted>>

\* handler: bin/dispatch#pre_merge_check, bin/dispatch#hand_back_conflict, dispatcher/merge.py#mergeable, dispatcher/reviewsession.py#hold
\* (today: a tick reads nothing about main, so the conflict stays unseen until the merge runs; with UPDATE GitHub is asked first)
TickSeesConflict == phase = "waiting" /\ conflict /\ ~ticked /\ (~UPDATE \/ overlap) /\ ticked' = TRUE
    /\ (IF PROPOSED THEN Handback ELSE UNCHANGED <<phase, wasted>>)
    /\ UNCHANGED <<conflict, overlap, approved, moves, bad>>

\* owner, 7 Dec 2026: Merge is taken at any time, never pinned to a head, and stands through every update with main
\* handler: bin/dispatch#answer_review
OwnerMerge == phase \in {"waiting", "updating"} /\ ~approved /\ approved' = TRUE
    /\ UNCHANGED <<phase, conflict, overlap, ticked, moves, bad, wasted>>

\* handler: bin/dispatch#tick_task, bin/dispatch#merge_failed, bin/dispatch#hand_back_conflict
TryMerge == phase = "waiting" /\ (approved \/ Red = "MergedOnlyOnMerge") /\ (~conflict \/ ~UPDATE \/ overlap)
    /\ (IF conflict THEN Handback ELSE (phase' = "merged" /\ UNCHANGED wasted))
    /\ bad' = (bad \/ (~PROPOSED /\ conflict))
    /\ UNCHANGED <<conflict, overlap, ticked, approved, moves>>

\* the build worker merges main and pushes
\* handler: bin/dispatch#start_pending
WorkerUpdates == phase = "updating" /\ phase' = "verifying" /\ conflict' = FALSE /\ overlap' = FALSE /\ ticked' = FALSE
    /\ UNCHANGED <<approved, moves, bad, wasted>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#keep_page, dispatcher/reviewsession.py#repin
Verified == phase = "verifying" /\ phase' = "waiting" /\ UNCHANGED <<conflict, overlap, ticked, approved, moves, bad, wasted>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ GitHubUpdates \/ TickSeesConflict \/ OwnerMerge \/ TryMerge \/ WorkerUpdates \/ Verified \/ Done

Spec == Init /\ [][Next]_vars

\* bad: a merge was tried on a conflicting head (today.cfg models no pre-merge check, so it is tried and fails)
NoMergeTriedOnConflict == ~bad
\* only the owner's Merge merges, and it is never lost: approved never goes back to FALSE
MergedOnlyOnMerge == phase = "merged" => approved
\* the owner, 7 Dec 2026 (#758): "the implementor only for a real overlap"
NoBuildRoundWithoutOverlap == ~wasted
====
