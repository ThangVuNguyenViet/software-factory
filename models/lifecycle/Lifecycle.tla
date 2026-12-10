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
\* outside: bin/dispatch#back_to_gate - a UI PR without an approved prototype goes back to the prototype (the ui marking changed late)
\* outside: dispatcher/ledger.py#revert - a step label someone set by hand is put back
\* outside: dispatcher/adopt.py#adopt - an issue adopted with its answers already on it
EXTENDS Naturals, FiniteSets

CONSTANT MaxRework
\* MaxRounds: review rounds before the merge gate opens anyway (dispatcher.yaml verify max_rounds, ADR 0046: at most 3)
CONSTANT MaxRounds
\* Red: the name of the rule whose guard is taken out ("none" in the checked config). Each red/<Rule>.cfg sets it, and
\* tests/test_model_red_twins.py checks that TLC then reports that rule broken (ADR 0034: a rule no twin breaks proves nothing).
CONSTANT Red

\* A signal ticket (sf#830, carehub ADR-0020): the night watch filed it; it is settled, never grilled, and after its merge the loop may
\* say the error is still firing: one more fix (round 2), and a miss after that stops for the owner. round counts the fixes,
\* mergeRound is the fix the owner's Merge was given for; sentBack counts his Send backs on the second-miss page (bounded at 1).
VARIABLES step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack

vars == <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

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
  ELSE IF step = "verify" THEN IF verdict = "approve" \/ (verdict = "changes" /\ rounds >= MaxRounds) \/ Red = "ReviewedBeforeMerge" THEN "move"
                              ELSE IF verdict = "changes" THEN "back" ELSE "wait"
  ELSE IF built THEN "move" ELSE "wait"

Rework(to) == /\ step' = to
              /\ returns' = returns + 1
              /\ built' = FALSE
              /\ verdict' = "none"
              /\ UNCHANGED rounds

Init == /\ step = "grill"
        /\ ui \in BOOLEAN
        /\ shown \in IF ui THEN BOOLEAN ELSE {FALSE}
        /\ stacked \in BOOLEAN
        /\ docs \in IF stacked THEN {FALSE} ELSE BOOLEAN    \* the PR turns out docs-only (ADR 0018: merged at verify, no review page)
        /\ approvals = {}
        /\ returns = 0
        /\ built = FALSE
        /\ pr = FALSE
        /\ verdict = "none"
        /\ rounds = 0
        /\ baseMerged = FALSE
        /\ stopped = FALSE
        /\ signal \in BOOLEAN
        /\ round = 1
        /\ mergeRound = 0
        /\ sentBack = 0

\* handler: dispatcher/ledger.py#record_approval, dispatcher/ledger.py#_approve, bin/dispatch#main, bin/dispatch#settle
ApproveGrill == /\ step = "grill" /\ ~stopped /\ "grill" \notin approvals /\ ~signal
                /\ approvals' = approvals \cup {"grill"} \cup (IF shown /\ ui THEN {"prototype"} ELSE {})
                /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: dispatcher/ledger.py#record_approval, bin/dispatch#carry_out_ask
ApprovePrototype == /\ step = "prototype-gate" /\ ~stopped /\ "prototype" \notin approvals
                    /\ approvals' = approvals \cup {"prototype"}
                    /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: bin/dispatch#answer_review
ApproveMerge == /\ step = "merge-gate" /\ ~stopped /\ "merge" \notin approvals
                /\ approvals' = approvals \cup {"merge"}
                /\ mergeRound' = round
                /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, sentBack>>

\* handler: bin/dispatch#send_back, bin/dispatch#carry_out_ask
SendBack == /\ step \in {"prototype-gate", "merge-gate"} /\ ~stopped /\ GateOf(step) \notin approvals
            /\ Rework(ReworkOf(step))
            /\ UNCHANGED <<ui, shown, stacked, docs, approvals, pr, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: bin/dispatch#main, dispatcher/ledger.py#record_artifacts
WorkerDone == /\ step \in {"prototype", "build"} /\ ~stopped /\ ~built
              /\ built' = TRUE
              /\ pr' = (pr \/ step = "build")
              /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* ADR 0046 (owner, 9 Dec 2026): a fresh Opus reviewer worker reviews the PR head in a GitHub review: approve, or request changes,
\* which counts a round. The dispatcher reads the verdict at the head; the next head has none until the reviewer reads it.
\* handler: dispatcher/prs.py#verdicts
ReviewApproves == /\ step = "verify" /\ ~stopped /\ ~docs /\ verdict = "none"
                  /\ verdict' = "approve"
                  /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: dispatcher/prs.py#verdicts
ReviewRequestsChanges == /\ step = "verify" /\ ~stopped /\ ~docs /\ verdict = "none"
                         /\ verdict' = "changes"
                         /\ rounds' = IF rounds < MaxRounds THEN rounds + 1 ELSE rounds
                         /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: bin/dispatch#verify_failed, bin/dispatch#test_evidence
VerifyFails == /\ step = "verify" /\ ~stopped /\ ~docs /\ verdict = "none"
               /\ Rework("build")
               /\ UNCHANGED <<ui, shown, stacked, docs, approvals, pr, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* The PR this one is stacked on merges (ADR 0028). Only its order against this PR's merge matters, so the model lets it merge while
\* this one waits at the review page.
\* handler: dispatcher/stack.py#merge_waits
BaseMerges == /\ stacked /\ ~baseMerged /\ step = "merge-gate" /\ ~docs
              /\ baseMerged' = TRUE
              /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, stopped, signal, round, mergeRound, sentBack>>

\* A child ticket inherits the prototype its parent's design session showed the owner.
\* handler: bin/dispatch#inherit_design, dispatcher/ledger.py#approve_from_parent
InheritPrototype == /\ step \in {"prototype", "prototype-gate"} /\ ~stopped /\ "prototype" \notin approvals
                    /\ approvals' = approvals \cup {"prototype"}
                    /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* The design session finds the task has no screens after all (dispatcher/ui.py decides from facts; paino#144, 6 Dec 2026).
\* handler: dispatcher/ui.py#from_artifacts
NoScreens == /\ ui /\ step \in {"prototype", "prototype-gate"} /\ ~stopped
             /\ ui' = FALSE
             /\ UNCHANGED <<step, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#move, dispatcher/ledger.py#_relabel
TickMove == /\ Decision = "move"
            /\ step' = ResolveNext(step)
            /\ built' = FALSE
            /\ UNCHANGED <<ui, shown, stacked, docs, approvals, returns, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* A request changes below the round cap goes back to the implementor; a review round is no rework round (max_rounds counts it).
\* handler: dispatcher/steps.py#next_action, dispatcher/steps.py#_verify, bin/dispatch#tick_task, dispatcher/ledger.py#move
TickBack == /\ Decision = "back"
            /\ step' = "build"
            /\ built' = FALSE
            /\ verdict' = "none"
            /\ UNCHANGED <<ui, shown, stacked, docs, approvals, returns, pr, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#finish
TickMerge == /\ Decision = "merge" /\ (~stacked \/ baseMerged \/ docs \/ Red = "StackMergesBottomUp")
             /\ step' = "done"
             /\ UNCHANGED <<ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* handler: dispatcher/steps.py#next_action, bin/dispatch#tick_task, dispatcher/ledger.py#stop
TickStop == /\ Decision = "stop"
            /\ stopped' = TRUE
            /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, signal, round, mergeRound, sentBack>>

\* A signal ticket is settled at intake in ADR-0020's words; the owner is asked only at Merge (the 3-a-day cap only delays this step).
\* handler: dispatcher/signals.py#settle_signal, bin/dispatch#signal_pass
SettleSignal == /\ signal /\ step = "grill" /\ ~stopped /\ "grill" \notin approvals
                /\ approvals' = approvals \cup {"grill", "prototype"}
                /\ UNCHANGED <<step, ui, shown, stacked, docs, returns, built, pr, verdict, rounds, baseMerged, stopped, signal, round, mergeRound, sentBack>>

\* The loop says the error still fires after the fix merged (or the night watch reopened the ticket): one more fix on the same ticket.
\* The owner's Merge was for the first fix, so it goes (its red twin keeps it).
\* handler: dispatcher/signals.py#retry, bin/dispatch#signal_pass
StillFiring == /\ signal /\ step = "done" /\ ~stopped /\ (round < 2 + sentBack \/ Red = "SignalFixesCapped") /\ round < 4
               /\ step' = "build" /\ round' = round + 1
               /\ approvals' = IF Red = "FixMergedByItsOwnMerge" THEN approvals ELSE approvals \ {"merge"}
               /\ built' = FALSE /\ pr' = FALSE /\ verdict' = "none" /\ rounds' = 0
               /\ UNCHANGED <<ui, shown, stacked, docs, returns, baseMerged, stopped, signal, mergeRound, sentBack>>

\* A miss after the second fix stops for the owner (his page: Send back, Hold, Close).
\* handler: dispatcher/signals.py#stop, bin/dispatch#signal_pass
SecondMiss == /\ signal /\ step = "done" /\ ~stopped /\ round >= 2 + sentBack
              /\ stopped' = TRUE
              /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, signal, round, mergeRound, sentBack>>

\* The owner's Send back on the second-miss page: one more fix, then him again (a rework-cap Send back is TickStop's, not this).
\* handler: dispatcher/ledger.py#reset_rework, bin/dispatch#answer_rework
OwnerSendsBackMiss == /\ signal /\ step = "done" /\ stopped /\ sentBack = 0
                      /\ stopped' = FALSE /\ sentBack' = 1
                      /\ UNCHANGED <<step, ui, shown, stacked, docs, approvals, returns, built, pr, verdict, rounds, baseMerged, signal, round, mergeRound>>

Finished == (step = "done" \/ stopped) /\ UNCHANGED vars

Next == ApproveGrill \/ ApprovePrototype \/ ApproveMerge \/ SendBack \/ WorkerDone \/ ReviewApproves \/ ReviewRequestsChanges \/ VerifyFails
        \/ BaseMerges \/ InheritPrototype \/ NoScreens \/ TickMove \/ TickBack \/ TickMerge \/ TickStop \/ SettleSignal \/ StillFiring \/ SecondMiss \/ OwnerSendsBackMiss
        \/ Finished

\* Rules (the owner's): a merge has his grill and Merge answers; screens are built only after an approved prototype; every PR is
\* reviewed before his Merge page (approved, or the last review round reached); a stacked PR merges after its base; no work round past
\* the rework cap.
MergeNeedsOwner == step = "done" => "grill" \in approvals /\ ("merge" \in approvals \/ docs)
ScreensNeedPrototype == (ui /\ step \in {"build", "verify", "merge-gate", "done"}) => "prototype" \in approvals
ReviewedBeforeMerge == (step \in {"merge-gate", "done"} /\ ~docs) => (verdict = "approve" \/ (verdict = "changes" /\ rounds >= MaxRounds))
StackMergesBottomUp == (step = "done" /\ stacked /\ ~docs) => baseMerged
ReworkCapped == returns <= MaxRework
\* sf#830 (carehub#1238 Q2, Q4): every merged fix had the owner's Merge for that fix; a signal ticket gets two fixes, then the owner,
\* and one more for each of his Send backs on the second-miss page.
FixMergedByItsOwnMerge == (step = "done" /\ ~docs) => mergeRound = round
SignalFixesCapped == round <= 2 + sentBack
====
