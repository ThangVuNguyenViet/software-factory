---- MODULE StackStart ----
\* A ticket "Blocked by" an open PR is built stacked on that PR's branch (ADR 0028). Main keeps moving and may change
\* a file the stacked change also edits. Today the build starts from the base branch as it is; proposed: the base takes main
\* (GitHub's branch update) right before the stacked build starts.
\* outside: dispatcher/stack.py#upkeep - the base-behind upkeep of sf#873 (PR #892) runs once the stacked PR exists
\* outside: bin/dispatch#try_branch_update - GitHub's update of a clean PR (ADR 0035) moves nothing the stacked change edits
EXTENDS Naturals
CONSTANTS Mode, MaxMain      \* Mode: "today" | "proposed"
VARIABLES phase, main, base, top, mainAtStart
vars == <<phase, main, base, top, mainAtStart>>

\* main, base, top: how many main changes to the shared file each has (top: what the stacked change was written against)
Init == phase = "waiting" /\ main = 0 /\ base = 0 /\ top = 0 /\ mainAtStart = 0

\* handler: bin/dispatch#pre_merge_check (main moving is outside the dispatcher; this is another PR merging)
MainMoves == main < MaxMain /\ phase # "merged" /\ main' = main + 1 /\ UNCHANGED <<phase, base, top, mainAtStart>>

\* handler: dispatcher/stack.py#plan
BlockerReady == phase = "waiting" /\ phase' = "ready" /\ UNCHANGED <<main, base, top, mainAtStart>>

\* handler: dispatcher/stack.py#plan, dispatcher/workers.py#start
StartBuild == phase = "ready" /\ phase' = "building" /\ mainAtStart' = main
              /\ (IF Mode = "proposed" THEN base' = main /\ top' = main ELSE base' = base /\ top' = base)
              /\ UNCHANGED main

\* handler: bin/dispatch#worker_done
BuildDone == phase = "building" /\ phase' = "gate" /\ UNCHANGED <<main, base, top, mainAtStart>>

\* handler: dispatcher/merge.py#run, bin/dispatch#pre_merge_check
Merge == phase = "gate" /\ top = main /\ phase' = "merged" /\ UNCHANGED <<main, base, top, mainAtStart>>

\* handler: bin/dispatch#hand_back_conflict
Conflict == phase = "gate" /\ top < main /\ phase' = "handback" /\ UNCHANGED <<main, base, top, mainAtStart>>

\* handler: bin/dispatch#hand_back_conflict (the implementor merges main and pushes)
FixConflict == phase = "handback" /\ phase' = "gate" /\ top' = main /\ UNCHANGED <<main, base, mainAtStart>>

Done == phase = "merged" /\ UNCHANGED vars

Next == MainMoves \/ BlockerReady \/ StartBuild \/ BuildDone \/ Merge \/ Conflict \/ FixConflict \/ Done

\* Rule: a stacked PR goes back to its implementor only for a main change made after its build started.
HandBackOnlyForNewMain == phase = "handback" => top >= mainAtStart
====
