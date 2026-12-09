---------------------------- MODULE Stack ----------------------------
\* A stacked PR (top) sits on another task's open PR (base). Main moves while both are open.
\* Mode = "today": the code as of 8 Dec 2026. Mode = "proposed": the design of sf#873.
\* Red names one rule whose guard is taken out of the proposed model (its red twin).
\* outside: dispatcher/gate.py - the tick's change gate and fingerprint; only when a step runs matters here
\* outside: dispatcher/hotfiles.py - how a stack edge is chosen (ADR 0035); the model starts with the stack in place
\* outside: bin/dispatch#try_branch_update - the merge gate's update of a PR on main (ADR 0035), not a stack's base
\* outside: dispatcher/merge.py#update_branch - the same GitHub call for the merge gate; the stack's is stack.py#base_takes_main
EXTENDS Naturals

CONSTANTS Mode, Red, MaxMain

VARIABLES main, baseHas, topHas, base, top, retargeted, done, onMain
vars == <<main, baseHas, topHas, base, top, retargeted, done, onMain>>

Proposed == Mode = "proposed"
Guard(rule) == Proposed /\ Red # rule

Init == /\ main = 0 /\ baseHas = 0 /\ topHas = 0
        /\ base = "open" /\ top = "building"
        /\ retargeted = FALSE /\ done = FALSE /\ onMain = FALSE

\* handler: dispatcher/merge.py#run
MainMoves == /\ main < MaxMain /\ main' = main + 1
             /\ UNCHANGED <<baseHas, topHas, base, top, retargeted, done, onMain>>

\* handler: bin/dispatch#stack_upkeep, dispatcher/stack.py#upkeep, dispatcher/stack.py#base_takes_main, dispatcher/stack.py#fresh
BaseTakesMain == /\ base = "open" /\ baseHas < main /\ baseHas' = main
                 /\ UNCHANGED <<main, topHas, base, top, retargeted, done, onMain>>

\* handler: sdlc/WORKFLOW.md, dispatcher/stack.py#brief
TopTakesMain == /\ top \in {"building", "open"} /\ topHas < main
                /\ (Guard("OwnChangeOnly") => retargeted)
                /\ topHas' = main
                /\ UNCHANGED <<main, baseHas, base, top, retargeted, done, onMain>>

\* handler: bin/dispatch#stack_upkeep, dispatcher/stack.py#upkeep
TopTakesBase == /\ top \in {"building", "open"} /\ base = "open" /\ topHas < baseHas
                /\ topHas' = baseHas
                /\ UNCHANGED <<main, baseHas, base, top, retargeted, done, onMain>>

\* handler: bin/dispatch#scope_bleed, libexec/scope_bleed.py#check
WorkerDone == /\ top = "building"
              /\ (Guard("OwnChangeOnly") => (retargeted \/ topHas <= baseHas))
              /\ top' = "open"
              /\ UNCHANGED <<main, baseHas, topHas, base, retargeted, done, onMain>>

\* handler: bin/dispatch#merged_elsewhere, dispatcher/prs.py#landed
TopMergesIntoBase == /\ top = "open" /\ base = "open" /\ ~retargeted
                     /\ top' = "inBase"
                     /\ done' = IF Guard("DoneMeansOnMain") THEN FALSE ELSE TRUE
                     /\ UNCHANGED <<main, baseHas, topHas, base, retargeted, onMain>>

\* handler: bin/dispatch#stack_upkeep, dispatcher/stack.py#upkeep, dispatcher/prs.py#landed, bin/dispatch#adopt_hand_merge
BaseMerges == /\ base = "open" /\ baseHas = main
              /\ base' = "merged"
              /\ main' = IF main < MaxMain THEN main + 1 ELSE main
              /\ onMain' = (top = "inBase")
              /\ done' = (done \/ (Proposed /\ top = "inBase"))
              /\ retargeted' = (top \in {"building", "open"})
              /\ UNCHANGED <<baseHas, topHas, top>>

\* handler: bin/dispatch#stack_upkeep, dispatcher/stack.py#upkeep
BaseClosed == /\ base = "open" /\ base' = "closed"
              /\ retargeted' = (top \in {"building", "open"})
              /\ UNCHANGED <<main, baseHas, topHas, top, done, onMain>>

\* handler: dispatcher/merge.py#run, dispatcher/prs.py#landed
TopMerges == /\ top = "open" /\ retargeted
             /\ top' = "onMain" /\ onMain' = TRUE /\ done' = TRUE
             /\ UNCHANGED <<main, baseHas, topHas, base, retargeted>>

Settled == /\ top \in {"onMain", "inBase"} /\ base # "open" /\ UNCHANGED vars

Next == MainMoves \/ BaseTakesMain \/ TopTakesMain \/ TopTakesBase \/ WorkerDone
        \/ TopMergesIntoBase \/ BaseMerges \/ BaseClosed \/ TopMerges \/ Settled

\* The PR the owner and the critic read shows only the task's own change.
OwnChangeOnly == (top = "open" /\ ~retargeted) => topHas <= baseHas
\* A task is done only when its change is on main.
DoneMeansOnMain == done => onMain
=============================================================================
