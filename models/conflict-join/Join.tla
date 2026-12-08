---------------------------- MODULE Join ----------------------------
\* An approved PR waits at the merge gate while main moves under it (sf#874, from #669).
\* Mode = "today": the code as of 8 Dec 2026 (a conflict fix: merge main, run the tests, push; no critic, no test evidence, verify skipped).
\* Mode = "proposed": the round-1 recommendations (a conflict fix that joins code needs a test of the two together; clean updates as today).
\* Red names one rule whose guard is taken out of the proposed model (its red twin).
\* outside: dispatcher/stack.py#upkeep - stacks take main through their base (sf#873); this model is one PR on main
\* outside: dispatcher/merge.py#turn - one approved merge at a time per repo (ADR 0035): only the order changes
EXTENDS Naturals

CONSTANTS Mode, Red, MaxMain

VARIABLES pc, main, stale, conflictJoined, tested, cleanJoined
vars == <<pc, main, stale, conflictJoined, tested, cleanJoined>>

Proposed == Mode = "proposed"
Guard(rule) == Proposed /\ Red # rule

Init == /\ pc = "gate" /\ main = 0 /\ stale = "none"
        /\ conflictJoined = FALSE /\ tested = FALSE /\ cleanJoined = FALSE

\* handler: GitHub (another approved PR merges into main)
\* main's change meets this PR's: on the same lines (conflict), in the same function without a conflict (sameCode), or elsewhere (other)
MainMoves == /\ pc = "gate" /\ main < MaxMain /\ stale = "none"
             /\ main' = main + 1
             /\ stale' \in {"conflict", "sameCode", "other"}
             /\ UNCHANGED <<pc, conflictJoined, tested, cleanJoined>>

\* handler: dispatcher/merge.py#run
TryMerge == /\ pc = "gate" /\ stale = "none"
            /\ pc' = "merged"
            /\ UNCHANGED <<main, stale, conflictJoined, tested, cleanJoined>>

\* handler: dispatcher/merge.py#run (ADR 0035: GitHub's branch update), bin/dispatch#merge_failed
BranchUpdate == /\ pc = "gate" /\ stale \in {"sameCode", "other"}
                /\ cleanJoined' = (cleanJoined \/ stale = "sameCode")
                /\ stale' = "none"
                /\ UNCHANGED <<pc, main, conflictJoined, tested>>

\* handler: bin/dispatch#merge_failed, dispatcher/ledger.py#move (merge-gate -> build: merge conflict with main)
MergeConflicts == /\ pc = "gate" /\ stale = "conflict"
                  /\ pc' = "build"
                  /\ UNCHANGED <<main, stale, conflictJoined, tested, cleanJoined>>

\* handler: dispatcher/workers.py#conflict_message (the warm worker merges main, resolves, runs the tests, pushes)
\* it may or may not write a test that runs the two changes together
WorkerResolves == /\ pc = "build"
                  /\ pc' = "pushed" /\ stale' = "none"
                  /\ conflictJoined' = TRUE
                  /\ tested' \in BOOLEAN
                  /\ UNCHANGED <<main, cleanJoined>>

\* handler: bin/dispatch#worker-done (proposed: refuses a code conflict fix with no new or changed test)
WorkerDone == /\ pc = "pushed"
              /\ (Guard("ConflictJoinTested") => tested)
              /\ pc' = "gate"
              /\ UNCHANGED <<main, stale, conflictJoined, tested, cleanJoined>>

\* handler: dispatcher/workers.py#conflict_message (proposed: the refusal names the joined changes; the worker writes the test)
WorkerAddsTest == /\ pc = "pushed" /\ ~tested /\ Proposed
                  /\ tested' = TRUE
                  /\ UNCHANGED <<pc, main, stale, conflictJoined, cleanJoined>>

Done == pc = "merged" /\ UNCHANGED vars

Next == MainMoves \/ TryMerge \/ BranchUpdate \/ MergeConflicts \/ WorkerResolves \/ WorkerDone \/ WorkerAddsTest \/ Done

\* A PR whose conflict fix joined its code with main's reaches main only with a test that runs the two together.
ConflictJoinTested == (pc = "merged" /\ conflictJoined) => tested
\* A PR that took main's change to the same function without a conflict reaches main only with such a test.
CleanJoinTested == pc = "merged" => ~cleanJoined
=============================================================================
