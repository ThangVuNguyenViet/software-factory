---- MODULE StackStart ----
\* A ticket "Blocked by" an open PR is built stacked on that PR's branch (ADR 0028). Main keeps moving and may change
\* a file the stacked change also edits. Today the build starts from the base branch as it is; proposed (sf#896, ADR 0045):
\* right before the stacked build starts, GitHub is asked to merge main into the base branch, once per main head (Q5 A), and
\* the build starts only on a base that is not behind main; a clash there goes to the base's implementor (Q1 A).
\* One waiting ticket is modelled. The once-per-main-head mark is kept on the blocker, so a second ticket waiting on it asks nothing
\* more (tests/test_dispatch_stack.py, FreshBaseThroughTheTick, two tickets on one blocker).
\* outside: dispatcher/stack.py#upkeep - the base-behind upkeep of sf#873 (PR #892) runs once the stacked PR exists
\* outside: dispatcher/stack.py#base_takes_main - the same update for that upkeep (models/stack/Stack.tla BaseTakesMain)
\* outside: dispatcher/merge.py#update_branch - GitHub's update of a PR at the merge gate (ADR 0035), not of a stack's base
\* outside: bin/dispatch#try_branch_update - the merge gate's update of a clean PR (ADR 0035) moves nothing the stacked change edits
\* outside: bin/dispatch#stack_upkeep - the upkeep's messages, once the stacked PR exists
EXTENDS Integers
CONSTANTS Mode, MaxMain, Red      \* Mode: "today" | "proposed"; Red: the rule whose guard a red twin drops, else "none"
VARIABLES phase, main, base, top, mainAtStart, asked, update, asks
vars == <<phase, main, base, top, mainAtStart, asked, update, asks>>

\* main, base, top: how many main changes to the shared file each has (top: what the stacked change was written against).
\* asked: the main head the base's update was asked for (-1: never); update: what GitHub answered ("none" once it is settled).
Init == phase = "waiting" /\ main = 0 /\ base = 0 /\ top = 0 /\ mainAtStart = 0 /\ asked = -1 /\ update = "none" /\ asks = 0

\* Main moving is outside the dispatcher: another PR merging.
\* handler: bin/dispatch#pre_merge_check
MainMoves == main < MaxMain /\ phase # "merged" /\ main' = main + 1
             /\ UNCHANGED <<phase, base, top, mainAtStart, asked, update, asks>>

\* handler: dispatcher/stack.py#plan
BlockerReady == phase = "waiting" /\ phase' = "ready" /\ UNCHANGED <<main, base, top, mainAtStart, asked, update, asks>>

\* handler: dispatcher/stack.py#plan, dispatcher/stack.py#fresh, bin/dispatch#stack_wait
AskUpdate == Mode = "proposed" /\ phase = "ready" /\ base < main /\ (asked # main \/ Red = "UpdateOncePerMainHead")
             /\ asked' = main /\ asks' = asks + 1 /\ update' \in {"updating", "conflict"}
             /\ UNCHANGED <<phase, main, base, top, mainAtStart>>

\* GitHub merged main as it was when asked; the next read sees the base's new head.
\* handler: dispatcher/stack.py#fresh
UpdateLands == update = "updating" /\ base' = asked /\ update' = "none"
               /\ UNCHANGED <<phase, main, top, mainAtStart, asked, asks>>

\* The base's implementor merges main and pushes.
\* handler: bin/dispatch#stack_wait, bin/dispatch#hand_back_conflict
BaseFixes == update = "conflict" /\ base' = main /\ update' = "none"
             /\ UNCHANGED <<phase, main, top, mainAtStart, asked, asks>>

\* handler: dispatcher/stack.py#plan, bin/dispatch#tick_task, bin/dispatch#link_prose
StartBuild == phase = "ready" /\ (Mode = "today" \/ base = main)
              /\ phase' = "building" /\ mainAtStart' = main /\ top' = base
              /\ UNCHANGED <<main, base, asked, update, asks>>

\* The implementor runs dispatch worker-done.
\* handler: bin/dispatch#main
BuildDone == phase = "building" /\ phase' = "gate" /\ UNCHANGED <<main, base, top, mainAtStart, asked, update, asks>>

\* handler: dispatcher/merge.py#run, bin/dispatch#pre_merge_check
Merge == phase = "gate" /\ top = main /\ phase' = "merged" /\ UNCHANGED <<main, base, top, mainAtStart, asked, update, asks>>

\* handler: bin/dispatch#hand_back_conflict
Conflict == phase = "gate" /\ top < main /\ phase' = "handback" /\ UNCHANGED <<main, base, top, mainAtStart, asked, update, asks>>

\* The implementor merges main and pushes.
\* handler: bin/dispatch#hand_back_conflict
FixConflict == phase = "handback" /\ phase' = "gate" /\ top' = main /\ UNCHANGED <<main, base, mainAtStart, asked, update, asks>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ BlockerReady \/ AskUpdate \/ UpdateLands \/ BaseFixes \/ StartBuild \/ BuildDone \/ Merge \/ Conflict
        \/ FixConflict \/ Done

\* Rule: a stacked PR goes back to its implementor only for a main change made after its build started.
HandBackOnlyForNewMain == phase = "handback" => top >= mainAtStart

\* Rule (owner, 8 Dec 2026, Q5 A): the base is asked to take main at most once per main head.
UpdateOncePerMainHead == asks <= main
====
