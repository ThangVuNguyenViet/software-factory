---- MODULE RequiredCheck ----
EXTENDS Naturals
\* A PR at the merge gate of a repo that names a required check (carehub: "CareHub required checks"), sf#878.
\* outside: dispatcher/merge.py#turn - one approved merge at a time per repo is a wait before the merge (a stutter)
\* outside: bin/dispatch#pre_merge_check conflict path - conflicts and the implementor's update are the MergeGate model's (docs/models/merge-gate)
\* ci: the required check on the PR's current head.
\*   running  - it runs, or it and the checks it sums up are queued under 30 minutes
\*   green    - it passed
\*   failed   - a check it sums up ran and failed (a test, lint or journey failure)
\*   outage   - it says failure, but the checks it sums up never ran: GitHub cancelled them after a day in the queue (carehub #1241, #1192)
\*   down     - queued 30 minutes or more with no runner
CONSTANTS CHECKS, OUTAGE_IS_DOWN, BASELINE_WAITS, UI
CONSTANT Red
VARIABLES phase, ci, approved, said, promoted, wasted, mergedci
vars == <<phase, ci, approved, said, promoted, wasted, mergedci>>

Init == phase = "waiting" /\ ci = "running" /\ approved = FALSE /\ said = 0 /\ promoted = FALSE /\ wasted = FALSE /\ mergedci = "none"

\* GitHub's runners: the world, like another PR merging
CIEnds == phase = "waiting" /\ ci = "running" /\ ci' \in {"green", "failed"} /\ UNCHANGED <<phase, approved, said, promoted, wasted, mergedci>>
CIStalls == phase = "waiting" /\ ci = "running" /\ ci' = "down" /\ UNCHANGED <<phase, approved, said, promoted, wasted, mergedci>>
\* a day in the queue: GitHub cancels the jobs and the summing job reports failure
CICancels == phase = "waiting" /\ ci = "down" /\ ci' = "outage" /\ UNCHANGED <<phase, approved, said, promoted, wasted, mergedci>>
\* a runner comes back, or the CI fallback (sf#787) runs the checks on our machines and posts the result on the head
\* handler: (sf#787) the CI fallback posts a commit status named after the required check
CIRecovers == phase = "waiting" /\ ci \in {"down", "outage"} /\ ci' \in {"green", "failed"} /\ UNCHANGED <<phase, approved, said, promoted, wasted, mergedci>>

\* handler: bin/dispatch#answer_review
OwnerMerge == phase = "waiting" /\ ~approved /\ approved' = TRUE /\ UNCHANGED <<phase, ci, said, promoted, wasted, mergedci>>

IsDown == ci = "down" \/ (OUTAGE_IS_DOWN /\ ci = "outage")
IsFailed == ci = "failed" \/ (~OUTAGE_IS_DOWN /\ ci = "outage")

\* a tick reads a failed check: back to build, a rework round, the owner's Merge cleared; before his Merge it goes back before his page opens
\* handler: bin/dispatch#required_checks, dispatcher/merge.py#required_check, dispatcher/workers.py#checks_message
TickSeesFailed == CHECKS /\ phase = "waiting" /\ IsFailed
    /\ phase' = "fixing" /\ approved' = FALSE /\ wasted' = (wasted \/ ci = "outage")
    /\ UNCHANGED <<ci, said, promoted, mergedci>>

\* a tick reads CI down: said once per head on the waiting list and in the tick log, for the CI fallback; the merge waits
\* handler: bin/dispatch#required_checks
TickSeesDown == CHECKS /\ phase = "waiting" /\ IsDown /\ (said = 0 \/ Red = "CIDownSaidOnce") /\ said < 2
    /\ said' = said + 1 /\ UNCHANGED <<phase, ci, approved, promoted, wasted, mergedci>>

\* the build worker fixes the cause and pushes a new head; its checks run again
\* handler: bin/dispatch#start_pending
WorkerFixes == phase = "fixing" /\ phase' = "waiting" /\ ci' = "running" /\ said' = 0 /\ promoted' = FALSE
    /\ UNCHANGED <<approved, wasted, mergedci>>

\* a PR with screen pairs: the reviewed after images become the baseline in one commit on the PR branch, a new head
\* handler: dispatcher/merge.py#promote_baseline
Promote == UI /\ phase = "waiting" /\ approved /\ ~promoted /\ (~CHECKS \/ ci = "green")
    /\ promoted' = TRUE
    /\ (IF BASELINE_WAITS THEN ci' = "running" /\ said' = 0 ELSE UNCHANGED <<ci, said>>)
    /\ UNCHANGED <<phase, approved, wasted, mergedci>>

\* today the promotion and the merge are one step: the baseline head merges at once, its checks never ran
CheckOfMergedHead == IF UI /\ ~BASELINE_WAITS THEN "running" ELSE ci

\* handler: bin/dispatch#tick_task, dispatcher/merge.py#run
TryMerge == phase = "waiting" /\ approved /\ (~CHECKS \/ ci = "green" \/ Red = "NoMergeWithoutGreenCheck") /\ (~UI \/ promoted)
    /\ phase' = "merged" /\ mergedci' = CheckOfMergedHead
    /\ UNCHANGED <<ci, approved, said, promoted, wasted>>

Done == phase = "merged" /\ UNCHANGED vars

Next == CIEnds \/ CIStalls \/ CICancels \/ CIRecovers \/ OwnerMerge \/ TickSeesFailed \/ TickSeesDown \/ WorkerFixes \/ Promote \/ TryMerge \/ Done

\* owner, 7 Dec 2026 (sf#805): "the merge waits until CareHub required checks are green on that head"
NoMergeWithoutGreenCheck == phase = "merged" => mergedci = "green"
\* only the owner's Merge merges
MergedOnlyOnMerge == phase = "merged" => approved
\* owner, 7 Dec 2026 (sf#787): CI that is down is ours to run, never a build round for the implementor
NoBuildRoundForCIOutage == ~wasted
\* sf#805: "said once" on the waiting list, never every tick
CIDownSaidOnce == said <= 1
====
