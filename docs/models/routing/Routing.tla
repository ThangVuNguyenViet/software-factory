---- MODULE Routing ----
\* A new step:grill issue on one dispatcher tick (sf#686, ADR 0030): the fold check, the intake (routing) check, then its own design
\* session. The issue may be a planned child (it names its parent, or an open issue lists it on a "- #n" line); the owner may reopen a
\* closed issue with the `separate` label, at most twice.
\* outside: bin/dispatch#guess_fold - folded into Fold: the cheap model's guess closes the issue the same way fold_new does
\* outside: bin/dispatch#end_trackers - closes a design tracker whose tickets are all done, never a new issue
\* outside: bin/dispatch#answer_rework - closes a task the owner ended at its rework cap, past the new-issue step
\* outside: dispatcher/ledger.py#finish - closes a task that merged or ended, past the new-issue step
\* outside: dispatcher/workers.py#start - starting the issue's own design session is modelled as StartOwn
\* Remake today/ and proposed/: statechart Routing.tla --config <today|proposed>.cfg --view view.mjs --out <dir>, then copy model.json,
\* paths.json, chart.mmd, report.md and chart.lifecycle.json; tests/test_route_separate.py runs TLC and replays them.
EXTENDS Naturals
CONSTANT FIXED
VARIABLES status, separate, planned, reopens, closedWhileSeparate, closedWhilePlanned
vars == <<status, separate, planned, reopens, closedWhileSeparate, closedWhilePlanned>>

Init == status = "new" /\ separate = FALSE /\ planned \in BOOLEAN /\ reopens = 0
        /\ closedWhileSeparate = FALSE /\ closedWhilePlanned = FALSE

Closing == closedWhileSeparate' = (closedWhileSeparate \/ separate) /\ closedWhilePlanned' = (closedWhilePlanned \/ planned)

\* handler: bin/dispatch#fold_new, dispatcher/fold.py#is_new
Fold == status = "new" /\ ~separate /\ (FIXED => ~planned)
        /\ status' = "folded" /\ Closing /\ UNCHANGED <<separate, planned, reopens>>

\* handler: bin/dispatch#intake, dispatcher/route.py#needs_intake
Route == status = "new" /\ (FIXED => (~separate /\ ~planned))
        /\ status' = "routed" /\ Closing /\ UNCHANGED <<separate, planned, reopens>>

\* handler: bin/dispatch#tick
StartOwn == status = "new" /\ status' = "own" /\ UNCHANGED <<separate, planned, reopens, closedWhileSeparate, closedWhilePlanned>>

\* The owner's reopen is recorded against the decision it corrects.
\* handler: dispatcher/route.py#record_redirect
OwnerReopensSeparate == status \in {"folded", "routed"} /\ reopens < 2
        /\ status' = "new" /\ separate' = TRUE /\ reopens' = reopens + 1
        /\ UNCHANGED <<planned, closedWhileSeparate, closedWhilePlanned>>

Done == (status = "own" \/ (status \in {"folded", "routed"} /\ reopens = 2)) /\ UNCHANGED vars

Next == Fold \/ Route \/ StartOwn \/ OwnerReopensSeparate \/ Done

\* The owner's rule (sf#686): an issue labelled separate is never routed or folded; it runs as its own task.
SeparateIsNeverRouted == ~closedWhileSeparate
\* ADR 0030: a planned child of a design issue is never routed or folded; routing it back would undo the owner's split.
PlannedChildIsNeverRouted == ~closedWhilePlanned
====
