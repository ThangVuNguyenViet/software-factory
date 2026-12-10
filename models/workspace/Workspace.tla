---- MODULE Workspace ----
\* A dispatcher task's workspace, its worker, its owner page and the owner's answer (sf#691, ADR 0030). Mode "today" is the flow before
\* sf#701 (it breaks all three rules), "proposed" the flow after (it holds them): today.cfg and Workspace.cfg. Checked, tied to the code
\* and replayed by tests/test_workspace_model.py (resume, sf#702) and tests/test_workspace_removal_model.py (removal, sf#701). Each action names the code it stands for; `statechart handlers` fails on a function
\* that removes a workspace (`'worktree', 'rm'` / `'worktree', 'remove'`) and is in neither a handler nor an `outside` line.
\* Left out: wt-cap's git checks (dirty, unpushed: such a workspace is kept, so it only removes less) and a waiting page holding a
\* closed task's workspace ("page waits", tests/test_wt_cap.py), and a mistaken close and reopen (carehub#1135, sf#691 ticket 3).
\* outside: loop/scripts/after_merge.py#cleanup - removes only after the PR merged and nothing is unpushed (task closing)
\* outside: libexec/ui_baseline.py#_promote - its own throwaway worktree for a UI baseline, never a task's workspace
\* outside: bin/dispatch#end_trackers - a tracker's design session ends once every ticket is closed; a tracker is no task
\* Moved from docs/research/sf-691-model (sf#701, sf#702). Actions with no handler line stand for code outside this repo or not built yet:
\* DocMerges (a worker's own PR), OwnerAnswers (grill-with-ui server.mjs: Send to Agent writes events.jsonl), KeeperRestores (the page keeper, sf#700).
EXTENDS TLC
CONSTANT Mode            \* "today" or "proposed"
VARIABLES task, docpr, worker, ws, page, answer
vars == <<task, docpr, worker, ws, page, answer>>

Init == task = "open" /\ docpr = "none" /\ worker = "live" /\ ws = "present"
        /\ page = "up" /\ answer = "none"

\* a grill worker merges its design doc PR before the task ends (the worker's own `gh pr merge`)
DocMerges == task = "open" /\ docpr = "none" /\ docpr' = "merged" /\ UNCHANGED <<task, worker, ws, page, answer>>

\* the cleanup on every tick (today: the branch's PR merged is enough; proposed: the task is closed). The orphan rule (sf#826, ADR 0038)
\* removes a workspace Orca does not list, untouched 7 days, only after judge's task and page refusals; it skips the git checks after
\* saving the files as a patch and the unpushed commits as a bundle.
\* handler: libexec/wt-cap#judge, libexec/wt-cap#remove, libexec/wt-cap#remove_orphan, dispatcher/wtcap.py#run
WtCapRemoves == ws = "present" /\ (IF Mode = "today" THEN docpr = "merged" \/ task = "closed" ELSE task = "closed")
                /\ ws' = "removed" /\ worker' = "gone"
                /\ UNCHANGED <<task, docpr, page, answer>>

\* handler: hooks/claude/git-guardrail#open_task_refusal, hooks/pi/git-guardrail.ts#workspaceBlock, libexec/wt-cap#open_task
\* (a hand sweep by an agent: idle worker, clean, pushed; 6 Dec 07:04 UTC on brother-vm; proposed: the hook refuses it while the task is open)
SweepRemoves == ws = "present" /\ worker = "gone" /\ (Mode = "today" \/ task = "closed")
                /\ ws' = "removed" /\ UNCHANGED <<task, docpr, worker, page, answer>>

\* also an audit close, a crash, an owner close in Orca
\* handler: dispatcher/workers.py#stop, bin/dispatch#end_sessions
\* today a page served on the Mac from the worker's terminal dies with it
WorkerEnds == worker = "live" /\ worker' = "gone"
              /\ UNCHANGED <<task, docpr, ws, page, answer>>

\* the Mac's ssh tunnel to a VM page drops (sleep, network, ServerAlive), or the Mac terminal that served the page closes
\* handler: dispatcher/focus.py#tunnel
PageDies == page = "up" /\ page' = "dead" /\ UNCHANGED <<task, docpr, worker, ws, answer>>

\* proposed: the tick's page keeper serves the session folder again and reopens the tunnel (sf#700)
KeeperRestores == Mode = "proposed" /\ task = "open" /\ page = "dead"
                  /\ page' = "up" /\ UNCHANGED <<task, docpr, worker, ws, answer>>

\* grill-with-ui server.mjs: Send to Agent writes events.jsonl
OwnerAnswers == task = "open" /\ answer = "none" /\ page = "up"
                /\ answer' = (IF worker = "live" THEN "heard" ELSE "unheard")
                /\ UNCHANGED <<task, docpr, worker, ws, page>>

\* proposed: the tick resumes a fresh worker from the pushed branch; it drains the page's pending sends first (sf#702)
\* handler: bin/dispatch#tick_task, bin/dispatch#resume_lost, dispatcher/resume.py#lost
\* (owner, 9 Dec 2026) the replacement is Orca's retry of the same Task in the same workspace; after two retries the dead workspace's
\* work is pushed, then it is removed and one on the same branch is made in the same step, so ws stays "present" (one workspace).
\* Its own model: Replace.tla on PR #996 (OneWorkspace, NothingLost, Bounded).
\* handler: bin/dispatch#replace_worker, bin/dispatch#request_restart, dispatcher/replacement.py#replace, dispatcher/replacement.py#stop, dispatcher/replacement.py#remove
Resume == Mode = "proposed" /\ task = "open" /\ worker = "gone"
          /\ worker' = "live" /\ ws' = "present"
          /\ answer' = (IF answer = "unheard" THEN "heard" ELSE answer)
          /\ UNCHANGED <<task, docpr, page>>

\* merged and closed, or the owner's Close
\* handler: bin/dispatch#end_sessions
CloseTask == task = "open" /\ task' = "closed" /\ worker' = "gone" /\ UNCHANGED <<docpr, ws, page, answer>>

Done == task = "closed" /\ ws = "removed" /\ UNCHANGED vars

Next == DocMerges \/ WtCapRemoves \/ SweepRemoves \/ WorkerEnds \/ PageDies \/ KeeperRestores
        \/ OwnerAnswers \/ Resume \/ CloseTask \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(KeeperRestores) /\ WF_vars(Resume) /\ WF_vars(WtCapRemoves)

\* Rules the owner agrees to
WorkspaceKeptWhileOpen == ws = "removed" => task = "closed"
PageComesBack == [](task = "open" /\ page = "dead" => <>(page = "up" \/ task = "closed"))
AnswerIsHeard == [](answer = "unheard" => <>(answer = "heard" \/ task = "closed"))
====
