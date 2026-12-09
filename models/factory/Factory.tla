---- MODULE Factory ----
\* ADR 0046's core: one task, its GitHub issue the only store, moved by one function, advance(task, event), with a lease that
\* release(task) ends. Six states plus stopped: design, waiting-spec, build, checks, waiting-merge, done, stopped.
\* Events: a worker is done, the owner answers (Approve spec, Merge, Send back; any answer may arrive twice), CI finishes, the PR
\* merges (by the merge step or by hand), the PR head moves, a worker is lost and its lease expires. The tick calls the same advance
\* for every open task, and keeps nothing in memory: every variable here is on the issue (state: label, comments) or in git and Orca,
\* so a cold restart of the tick is a step that changes nothing and is not modelled.
\* Bounds: one task; at most MaxRework returns to build (red CI or Send back); PR heads 0..MaxHead; each owner answer sent at most MaxSends times (2: an answer arriving twice).
\* Left out: the owner's Change answer on the spec page (a second design round, the same shape as Send back), the owner reopening a
\* stopped task, stacked PRs (a base merging sends the child a rebase: one more worker-done round) and earned trust (an approval
\* recorded by code instead of the owner, the same Merge edge).
\* outside: dispatcher/core.py#tick - calls advance(task, "tick") for each open task; the same function, no state of its own
\* outside: dispatcher/core.py#load - reads the issue into a task; writes nothing
\* outside: dispatcher/core.py#move - the label and move record every action below writes (Label)
\* outside: dispatcher/core.py#run_effects - carries out the effects decide returned, on GitHub and Orca; decides nothing
EXTENDS Naturals, FiniteSets

CONSTANTS MaxRework, MaxHead, MaxSends, Red

States == {"design", "waiting-spec", "build", "checks", "waiting-merge", "done", "stopped"}
Gates == {"spec", "merge", "back"}

VARIABLES st,        \* the task's state (what advance last wrote)
          labels,    \* the state: labels on the issue
          lease,     \* "held": a worker's lease (its worktree, branch, processes, pages) is on the issue; "none": released
          live,      \* worker processes running for the task
          branches,  \* the build branches the task has had
          head,      \* PR head pushed so far (0: no PR yet)
          ci,        \* CI on the current head: "none", "pending", "green", "red"
          approved,  \* the head the owner's Merge names (0: none)
          reworks,   \* returns to build
          sent,      \* owner answers sent per gate (the page may send one twice)
          inbox,     \* owner answers not yet handled per gate
          merged,    \* the merge step merged the PR
          mergedOk,  \* it merged the head the owner named, with CI green
          hand,      \* the PR was merged by hand outside the merge step
          specActs,  \* times an Approve spec answer moved the task
          carry      \* the approved head a conflict fix keeps the owner's Merge for (0: none)

vars == <<st, labels, lease, live, branches, head, ci, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

Init == /\ st = "design" /\ labels = {"design"} /\ lease = "held" /\ live = 1 /\ branches = {}
        /\ head = 0 /\ ci = "none" /\ approved = 0 /\ reworks = 0
        /\ sent = [g \in Gates |-> 0] /\ inbox = [g \in Gates |-> 0]
        /\ merged = FALSE /\ mergedOk = TRUE /\ hand = FALSE /\ specActs = 0 /\ carry = 0

\* What advance writes when it moves the task: one state: label, the old one removed.
Label(s) == labels' = IF Red = "OneState" THEN labels \cup {s} ELSE {s}

\* A build worker starts on the task's one branch; a worker already running for it is never doubled.
StartBuild == /\ live' = IF Red = "OneWorker" THEN live + 1 ELSE 1
              /\ lease' = "held"
              /\ branches' = IF branches = {} THEN {"b1"} ELSE branches

\* release(task): the lease and everything it owns end, in one place.
Release == lease' = "none" /\ live' = 0

\* handler: dispatcher/core.py#on_worker_done, dispatcher/core.py#advance
DesignDone == /\ st = "design" /\ live = 1
              /\ st' = "waiting-spec" /\ Label("waiting-spec") /\ live' = 0
              /\ UNCHANGED <<lease, branches, head, ci, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* handler: dispatcher/core.py#on_worker_done, dispatcher/core.py#advance
BuildDone == /\ st = "build" /\ live >= 1 /\ head < MaxHead
             /\ st' = "checks" /\ Label("checks") /\ live' = 0 /\ head' = head + 1 /\ ci' = "pending"
             /\ approved' = IF carry > 0 /\ carry = approved THEN head + 1 ELSE approved
             /\ UNCHANGED <<lease, branches, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* The merge finds the PR in conflict with main: back to build to merge main in, no rework, and the owner's Merge carries to the
\* fixed head (fixing conflicts never needs him); the fixed head's checks still run.
\* handler: dispatcher/core.py#on_conflict, dispatcher/mergestep.py#merge, dispatcher/core.py#start_worker
Conflict == /\ st = "waiting-merge" /\ approved > 0 /\ head < MaxHead /\ ~merged
            /\ st' = "build" /\ Label("build") /\ StartBuild /\ carry' = approved
            /\ UNCHANGED <<head, ci, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* The owner presses a button on a page; the page server writes it as a comment (a second press is a second comment).
\* handler: dispatcher/pageserver.py#answer
OwnerSends(g) == /\ sent[g] < MaxSends /\ st \notin {"done", "stopped"}
                 /\ (g = "spec" => st = "waiting-spec") /\ (g \in {"merge", "back"} => st = "waiting-merge")
                 /\ sent' = [sent EXCEPT ![g] = @ + 1] /\ inbox' = [inbox EXCEPT ![g] = @ + 1]
                 /\ UNCHANGED <<st, labels, lease, live, branches, head, ci, approved, reworks, merged, mergedOk, hand, specActs, carry>>

\* advance(task, "answered"): an answer acts only in the state its page asked in; in any other state it changes nothing.
Fits(g) == IF Red \in {"AnswerOnce", "OneWorker"} THEN TRUE
           ELSE \/ g = "spec" /\ st = "waiting-spec"
                \/ g \in {"merge", "back"} /\ st = "waiting-merge"

\* handler: dispatcher/core.py#on_answer, dispatcher/core.py#advance, dispatcher/core.py#start_worker
ApproveSpec == /\ inbox["spec"] > 0 /\ Fits("spec") /\ st \notin {"done", "stopped"}
               /\ inbox' = [inbox EXCEPT !["spec"] = @ - 1]
               /\ st' = "build" /\ Label("build") /\ StartBuild
               /\ UNCHANGED <<head, ci, approved, reworks, sent, merged, mergedOk, hand, carry>> /\ specActs' = specActs + 1

\* handler: dispatcher/core.py#on_answer, dispatcher/core.py#advance
ApproveMerge == /\ inbox["merge"] > 0 /\ Fits("merge") /\ st \notin {"done", "stopped"}
                /\ inbox' = [inbox EXCEPT !["merge"] = @ - 1]
                /\ approved' = head
                /\ UNCHANGED <<st, labels, lease, live, branches, head, ci, reworks, sent, merged, mergedOk, hand, specActs, carry>>

\* handler: dispatcher/core.py#on_answer, dispatcher/core.py#advance, dispatcher/core.py#start_worker
SendBack == /\ inbox["back"] > 0 /\ Fits("back") /\ st \notin {"done", "stopped"} /\ reworks < MaxRework
            /\ inbox' = [inbox EXCEPT !["back"] = @ - 1]
            /\ st' = "build" /\ Label("build") /\ StartBuild /\ reworks' = reworks + 1 /\ approved' = 0
            /\ UNCHANGED <<head, ci, sent, merged, mergedOk, hand, specActs, carry>>

\* An answer that fits no state is read and dropped: the comment stays, nothing moves.
\* handler: dispatcher/core.py#on_answer, dispatcher/core.py#fits
Ignore(g) == /\ inbox[g] > 0 /\ ~Fits(g)
             /\ inbox' = [inbox EXCEPT ![g] = @ - 1]
             /\ UNCHANGED <<st, labels, lease, live, branches, head, ci, approved, reworks, sent, merged, mergedOk, hand, specActs, carry>>

\* handler: dispatcher/core.py#on_ci, dispatcher/core.py#advance
CIGreen == /\ st = "checks" /\ ci = "pending"
           /\ ci' = "green" /\ st' = "waiting-merge" /\ Label("waiting-merge")
           /\ UNCHANGED <<lease, live, branches, head, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* handler: dispatcher/core.py#on_ci, dispatcher/core.py#advance, dispatcher/core.py#start_worker
CIRedRework == /\ st = "checks" /\ ci = "pending" /\ reworks < MaxRework
               /\ ci' = "red" /\ st' = "build" /\ Label("build") /\ StartBuild /\ reworks' = reworks + 1
               /\ UNCHANGED <<head, approved, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* At the rework cap the task stops with its reason and the lease ends: the owner is asked on a page.
\* handler: dispatcher/core.py#on_ci, dispatcher/core.py#advance, dispatcher/core.py#release
CIRedStop == /\ st = "checks" /\ ci = "pending" /\ reworks >= MaxRework
             /\ ci' = "red" /\ st' = "stopped" /\ Label("stopped")
             /\ IF Red = "LeaseEnds" THEN UNCHANGED <<lease, live>> ELSE Release
             /\ UNCHANGED <<branches, head, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* Someone pushes to the PR while it waits for the owner: CI runs again on the new head.
\* handler: dispatcher/core.py#on_push, dispatcher/core.py#advance
HeadMoves == /\ st = "waiting-merge" /\ head < MaxHead
             /\ head' = head + 1 /\ ci' = "pending" /\ st' = "checks" /\ Label("checks")
             /\ UNCHANGED <<lease, live, branches, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* The merge step: the head the owner named, CI green on it, then gh pr merge --match-head-commit.
\* handler: dispatcher/core.py#on_merge_ready, dispatcher/mergestep.py#merge, dispatcher/core.py#advance, dispatcher/core.py#release
Merge == /\ st = "waiting-merge" /\ ~merged
         /\ IF Red = "MergeSafe" THEN approved > 0 ELSE (approved = head /\ approved > 0 /\ ci = "green")
         /\ merged' = TRUE /\ mergedOk' = (approved = head /\ ci = "green")
         /\ st' = "done" /\ Label("done") /\ Release
         /\ UNCHANGED <<branches, head, ci, approved, reworks, sent, inbox, hand, specActs, carry>>

\* A PR merged outside the merge step: the task follows it to done and releases.
\* handler: dispatcher/core.py#on_merged, dispatcher/core.py#advance, dispatcher/core.py#release
MergedByHand == /\ st \in {"checks", "waiting-merge"} /\ ~merged
                /\ hand' = TRUE /\ st' = "done" /\ Label("done") /\ Release
                /\ UNCHANGED <<branches, head, ci, approved, reworks, sent, inbox, merged, mergedOk, specActs, carry>>

\* A worker dies (machine sleeps, account refused): its lease stays on the issue.
\* handler: dispatcher/core.py#on_lease_expired
WorkerLost == /\ st \in {"design", "build"} /\ live >= 1
              /\ live' = live - 1
              /\ UNCHANGED <<st, labels, lease, branches, head, ci, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* No progress for the lease's time: a new worker starts on the same branch, briefed from the issue.
\* handler: dispatcher/core.py#on_lease_expired, dispatcher/core.py#start_worker
LeaseExpired == /\ st \in {"design", "build"} /\ live = 0 /\ lease = "held"
                /\ live' = 1
                /\ branches' = IF Red = "SameBranch" /\ st = "build" THEN branches \cup {"b2"} ELSE branches
                /\ UNCHANGED <<st, labels, lease, head, ci, approved, reworks, sent, inbox, merged, mergedOk, hand, specActs, carry>>

\* The task has ended, or waits on the owner, who has not answered yet.
Rest == /\ (st \in {"done", "stopped"} \/ (st \in {"waiting-spec", "waiting-merge"} /\ \A g \in Gates : inbox[g] = 0))
        /\ UNCHANGED vars

Next == \/ DesignDone \/ BuildDone \/ ApproveSpec \/ ApproveMerge \/ SendBack \/ CIGreen \/ CIRedRework \/ CIRedStop
        \/ HeadMoves \/ Conflict \/ Merge \/ MergedByHand \/ WorkerLost \/ LeaseExpired \/ Rest
        \/ \E g \in Gates : OwnerSends(g) \/ Ignore(g)

\* Rules
OneState == labels = {st}                                             \* no task is in two states
OneWorker == live <= 1                                                \* one worker per task
AnswerOnce == specActs <= 1                                           \* an answer arriving twice changes nothing
LeaseEnds == st \in {"done", "stopped"} => (lease = "none" /\ live = 0)    \* every lease ends with release
SameBranch == Cardinality(branches) <= 1                              \* a lost worker restarts on the same branch
MergeSafe == merged => mergedOk                                       \* a merge only at the head the owner named, CI green
====
