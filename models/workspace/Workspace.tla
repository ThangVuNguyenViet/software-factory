---- MODULE Workspace ----
\* A dispatcher task's workspace, its worker, its owner page and the owner's answer (sf#691).
\* outside: libexec/wt-cap#judge - the git checks (dirty, unpushed) are folded into "removed"; merged-PR cleanup of a closed task is CloseTask
\* outside: loop/scripts/after_merge.py#cleanup - removes only after the PR merged and nothing is unpushed (task closing)
\* outside: bin/dispatch#end_trackers - a tracker's design session ends once every ticket is closed; a tracker is no task
\* Moved from docs/research/sf-691-model (sf#702). Actions with no handler line stand for code outside this repo or not built yet:
\* DocMerges (a worker's own PR), SweepRemoves (a hand sweep), OwnerAnswers (grill-with-ui server.mjs: Send to Agent writes events.jsonl),
\* KeeperRestores (the page keeper, sf#700).
EXTENDS TLC
CONSTANT Mode            \* "today" or "proposed"
VARIABLES task, docpr, worker, ws, page, answer
vars == <<task, docpr, worker, ws, page, answer>>

Init == task = "open" /\ docpr = "none" /\ worker = "live" /\ ws = "present"
        /\ page = "up" /\ answer = "none"

\* a grill worker merges its design doc PR before the task ends
DocMerges == task = "open" /\ docpr = "none" /\ docpr' = "merged" /\ UNCHANGED <<task, worker, ws, page, answer>>

\* today a merged branch PR is enough; proposed: the task is closed
\* handler: dispatcher/wtcap.py#run
WtCapRemoves == ws = "present" /\ (IF Mode = "today" THEN docpr = "merged" \/ task = "closed" ELSE task = "closed")
                /\ ws' = "removed" /\ worker' = "gone"
                /\ UNCHANGED <<task, docpr, page, answer>>

\* a hand sweep by an agent: idle worker, clean, pushed; 6 Dec 07:04 UTC on brother-vm
SweepRemoves == Mode = "today" /\ ws = "present" /\ worker = "gone"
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
