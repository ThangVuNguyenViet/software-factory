---- MODULE Lifecycle ----
\* The dispatcher's task lifecycle (dispatcher.yaml steps, dispatcher/steps.py next_action, bin/dispatch): one task from the design
\* session to the merge. Checked by tests/test_lifecycle_model.py with the statechart skill on every suite run.
\*
\* Each action names the code it stands for (`\* handler: file#function`); `statechart handlers` fails when a function that changes a
\* task's step or approvals is in neither a handler nor an `outside` line below.
\*
\* Bounds: one task; at most MaxRework returns (checked with 2; dispatcher.yaml max_rework is 3, and the cap works the same at any value).
\* A stacked PR is never docs-only in the model. Left out: earned autonomy (trusted_merge), a failed merge,
\* the owner's answer on a stopped task's card, the PR head moving at merge-gate, a step label set by hand (the guards put it back;
\* libexec/lifecycle-events marks those moves as a resync), and screens found late in the PR (back_to_gate).
\* outside: bin/dispatch#trusted_merge - earned autonomy records approved:merge for a trusted kind of PR
\* outside: bin/dispatch#self_gates - software-factory work: the agent's own grill answer and the prototype gate are recorded by code (owner, 8 Dec 2026)
\* outside: bin/dispatch#self_merge - software-factory work records approved:merge at a verified head with green checks; the check still runs first
\* outside: bin/dispatch#adopt_hand_merge - a PR merged by hand: the task follows it to done
\* outside: bin/dispatch#merge_failed - a failed merge or a moved head sends the task back to build or verify
\* outside: bin/dispatch#hand_back_conflict - a PR that conflicts with main (seen by the pre-merge check or the merge) goes back to build; docs/models/merge-gate models it
\* outside: bin/dispatch#required_checks - a PR whose required check failed (a job ran and failed) goes back to build, the owner's Merge kept; docs/models/required-check models it (sf#878)
\* outside: bin/dispatch#back_to_gate - a UI PR without an approved prototype goes back to the prototype (the ui marking changed late)
\* outside: dispatcher/ledger.py#revert - a step label someone set by hand is put back
\* outside: dispatcher/adopt.py#adopt - an issue adopted with its answers already on it
EXTENDS Naturals, FiniteSets

CONSTANT MaxRework
\* Red: the name of the rule whose guard is taken out ("none" in the checked config). Each red/<Rule>.cfg sets it, and
\* tests/test_model_red_twins.py checks that TLC then reports that rule broken (ADR 0034: a rule no twin breaks proves nothing).
CONSTANT Red

VARIABLES step, ui, shown, stacked, docs, approvals, returns, built, pr, critic, verified, baseMerged, stopped

vars == <<step, ui, shown, stacked, docs, approvals, returns, built, pr, critic, verified, baseMerged, stopped>>

Steps == {"grill", "prototype", "prototype-gate", "build", "verify", "merge-gate", "done"}
Gates == {"grill", "prototype-gate", "merge-gate"}
GateOf(s) == CASE s = "grill" -> "grill" [] s = "prototype-gate" -> "prototype" [] OTHER -> "merge"
Applies(s) == s \notin {"prototype", "prototype-gate"} \/ ui
NextOf(s) == CASE s = "grill" -> "prototype"
               [] s = "prototype" -> "prototype-gate"
               [] s = "prototype-gate" -> "build"
               [] s = "build" -> "verify"
               [] s = "verify" -> "merge-gate"
               [] OTHER -> "done"
ResolveNext(s) == IF Applies(NextOf(s)) THEN NextOf(s) ELSE IF Applies(NextOf(NextOf(s))) THEN NextOf(NextOf(s)) ELSE "build"
\* the rule a gate's answer guards (its red twin lets the step pass the gate unanswered)
GateRule(s) == CASE s = "merge-gate" -> "MergeNeedsOwner" [] s = "prototype-gate" -> "ScreensNeedPrototype" [] OTHER -> "(the grill)"
ReworkOf(s) == IF s = "prototype-gate" THEN "prototype" ELSE "build"

\* What next_action decides for the task now (its order of checks).
Decision ==
  IF stopped \/ step = "done" THEN "wait"
  ELSE IF returns >= MaxRework /\ Red # "ReworkCapped" /\ ~(step \in Gates /\ GateOf(step) \in approvals) THEN "stop"
  ELSE IF ~Applies(step) THEN "move"
  ELSE IF docs /\ pr /\ step \in {"verify", "merge-gate"} THEN "merge"
  ELSE IF step = "prototype" /\ "prototype" \in approvals THEN "move"
  ELSE IF step \in Gates THEN
         IF GateOf(step) \notin approvals /\ Red # GateRule(step) THEN "wait"
         ELSE IF step # "merge-gate" THEN "move"
         ELSE IF pr THEN "merge" ELSE "wait"
  ELSE IF step = "verify" THEN IF critic = "small" \/ (critic = "big" /\ (verified \/ Red = "BigPRVerified")) THEN "move" ELSE "wait"
  ELSE IF built THEN "move" ELSE "wait"

Rework(to) == /\ step' = to
              /\ returns' = returns + 1
              /\ built' = FALSE
              /\ critic' = "none"
              /\ verified' = FALSE

Init == /\ step = "grill"
        /\ ui \in BOOLEAN
        /\ shown \in IF ui THEN BOOLEAN ELSE {FALSE}
        /\ stacked \in BOOLEAN
        /\ docs \in IF stacked THEN {FALSE} ELSE BOOLEAN    \* the PR turns out docs-only (ADR 0018: merged at verify, no review page)
        /\ approvals = {}
        /\ returns = 0
        /\ built = FALSE
        /\ pr = FALSE
        /\ critic = "none"
        /\ verified = FALSE
        /\ baseMerged = FALSE
        /\ stopped = FALSE

\* handler: dispatcher/ledger.py#record_approval, dispatcher/ledger.py#_approve, bin/dispatch#main, bin/dispatch#settle
ApproveGrill == /\ step = "grill" /\ ~stopped /\ "grill" \notin approvals
                /\ approvals' = approvals \cup {"grill"} \cup (IF shown /\ ui THEN {"prototype"} ELSE {})
                /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, critic, verified, baseMerged, stopped>>

\* handler: dispatcher/ledger.py#record_approval, bin/dispatch#carry_out_ask
ApprovePrototype == /\ step = "prototype-gate" /\ ~stopped /\ "prototype" \notin approvals
                    /\ approvals' = approvals \cup {"prototype"}
                    /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, critic, verified, baseMerged, stopped>>

\* handler: bin/dispatch#answer_review
ApproveMerge == /\ step = "merge-gate" /\ ~stopped /\ "merge" \notin approvals
                /\ approvals' = approvals \cup {"merge"}
                /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, critic, verified, baseMerged, stopped>>

\* handler: bin/dispatch#send_back, bin/dispatch#carry_out_ask
SendBack == /\ step \in {"prototype-gate", "merge-gate"} /\ ~stopped /\ GateOf(step) \notin approvals
            /\ Rework(ReworkOf(step))
            /\ UNCHANGED <<ui, shown, stacked, docs, approvals, pr, baseMerged, stopped>>

\* handler: bin/dispatch#main, dispatcher/ledger.py#record_artifacts
WorkerDone == /\ step \in {"prototype", "build"} /\ ~stopped /\ ~built
              /\ built' = TRUE
              /\ pr' = (pr \/ step = "build")
              /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, critic, verified, baseMerged, stopped>>

\* handler: bin/critic-decide#main
CriticDecides == /\ step = "verify" /\ ~stopped /\ critic = "none" /\ ~docs
                 /\ critic' \in {"small", "big"}
                 /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verified, baseMerged, stopped>>

\* handler: bin/dispatch#main, dispatcher/ledger.py#record_artifacts
VerifyPasses == /\ step = "verify" /\ ~stopped /\ critic = "big" /\ ~verified
                /\ verified' = TRUE
                /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, critic, baseMerged, stopped>>

\* handler: bin/dispatch#verify_failed, bin/dispatch#test_evidence
VerifyFails == /\ step = "verify" /\ ~stopped /\ critic = "big" /\ ~verified
               /\ Rework("build")
               /\ UNCHANGED <<ui, shown, stacked, docs, approvals, pr, baseMerged, stopped>>

\* The PR this one is stacked on merges (ADR 0028). Only its order against this PR's merge matters, so the model lets it merge while
\* this one waits at the review page.
\* handler: dispatcher/stack.py#merge_waits
BaseMerges == /\ stacked /\ ~baseMerged /\ step = "merge-gate" /\ ~docs
              /\ baseMerged' = TRUE
              /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, critic, verified, stopped>>

\* A child ticket inherits the prototype its parent's design session showed the owner.
\* handler: bin/dispatch#inherit_design, dispatcher/ledger.py#approve_from_parent
InheritPrototype == /\ step \in {"prototype", "prototype-gate"} /\ ~stopped /\ "prototype" \notin approvals
                    /\ approvals' = approvals \cup {"prototype"}
                    /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, critic, verified, baseMerged, stopped>>

\* The design session finds the task has no screens after all (dispatcher/ui.py decides from facts; paino#144, 6 Dec 2026).
\* handler: dispatcher/ui.py#from_artifacts
NoScreens == /\ ui /\ step \in {"prototype", "prototype-gate"} /\ ~stopped
             /\ ui' = FALSE
             /\ UNCHANGED <<step, shown, stacked, docs, approvals, returns, built, pr, critic, verified, baseMerged, stopped>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#move, dispatcher/ledger.py#_relabel
TickMove == /\ Decision = "move"
            /\ step' = ResolveNext(step)
            /\ built' = FALSE
            /\ UNCHANGED <<ui, shown, stacked, docs, approvals, returns, pr, critic, verified, baseMerged, stopped>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#finish
TickMerge == /\ Decision = "merge" /\ (~stacked \/ baseMerged \/ docs \/ Red = "StackMergesBottomUp")
             /\ step' = "done"
             /\ UNCHANGED <<ui, shown, stacked, docs, approvals, returns, built, pr, critic, verified, baseMerged, stopped>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#stop
TickStop == /\ Decision = "stop"
            /\ stopped' = TRUE
            /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, critic, verified, baseMerged>>

Finished == (step = "done" \/ stopped) /\ UNCHANGED vars

Next == ApproveGrill \/ ApprovePrototype \/ ApproveMerge \/ SendBack \/ WorkerDone \/ CriticDecides \/ VerifyPasses \/ VerifyFails
        \/ BaseMerges \/ InheritPrototype \/ NoScreens \/ TickMove \/ TickMerge \/ TickStop \/ Finished

\* Rules (the owner's): a merge has his grill and Merge answers; screens are built only after an approved prototype; a big PR is
\* verified before his Merge page; a stacked PR merges after its base; no work round past the rework cap.
MergeNeedsOwner == step = "done" => "grill" \in approvals /\ ("merge" \in approvals \/ docs)
ScreensNeedPrototype == (ui /\ step \in {"build", "verify", "merge-gate", "done"}) => "prototype" \in approvals
BigPRVerified == (step \in {"merge-gate", "done"} /\ critic = "big" /\ ~docs) => verified
StackMergesBottomUp == (step = "done" /\ stacked /\ ~docs) => baseMerged
ReworkCapped == returns <= MaxRework
====
