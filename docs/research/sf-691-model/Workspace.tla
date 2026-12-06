---- MODULE Workspace ----
\* A dispatcher task's workspace, its worker, its owner page and the owner's answer (sf#691).
\* outside: libexec/wt-cap#judge - the git checks (dirty, unpushed) are folded into "removed"; merged-PR cleanup of a closed task is CloseTask
\* outside: loop/scripts/after_merge.py#cleanup - removes only after the PR merged and nothing is unpushed (task closing)
EXTENDS TLC
CONSTANT Mode            \* "today" or "proposed"
VARIABLES task, docpr, worker, ws, page, answer
vars == <<task, docpr, worker, ws, page, answer>>

Init == task = "open" /\ docpr = "none" /\ worker = "live" /\ ws = "present"
        /\ page = "up" /\ answer = "none"

\* handler: (a grill worker merges its design doc PR before the task ends)
DocMerges == task = "open" /\ docpr = "none" /\ docpr' = "merged" /\ UNCHANGED <<task, worker, ws, page, answer>>

\* handler: libexec/wt-cap#judge, dispatcher/wtcap.py#run (today: branch PR merged is enough; proposed: the task is closed)
WtCapRemoves == ws = "present" /\ (IF Mode = "today" THEN docpr = "merged" \/ task = "closed" ELSE task = "closed")
                /\ ws' = "removed" /\ worker' = "gone"
                /\ UNCHANGED <<task, docpr, page, answer>>

\* handler: (a hand sweep by an agent: idle worker, clean, pushed; 6 Dec 07:04 UTC on brother-vm)
SweepRemoves == Mode = "today" /\ ws = "present" /\ worker = "gone"
                /\ ws' = "removed" /\ UNCHANGED <<task, docpr, worker, page, answer>>

\* handler: dispatcher/workers.py#stop, bin/dispatch#end_sessions (also an audit close, a crash, an owner close in Orca)
\* today a page served on the Mac from the worker's terminal dies with it
WorkerEnds == worker = "live" /\ worker' = "gone"
              /\ UNCHANGED <<task, docpr, ws, page, answer>>

\* handler: dispatcher/focus.py#tunnel (the Mac's ssh tunnel to a VM page drops: sleep, network, ServerAlive), or the Mac terminal that served the page closes
PageDies == page = "up" /\ page' = "dead" /\ UNCHANGED <<task, docpr, worker, ws, answer>>

\* handler: (proposed) the tick's page keeper: serve the session folder again, reopen the tunnel
KeeperRestores == Mode = "proposed" /\ task = "open" /\ page = "dead"
                  /\ page' = "up" /\ UNCHANGED <<task, docpr, worker, ws, answer>>

\* handler: grill-with-ui server.mjs (Send to Agent writes events.jsonl)
OwnerAnswers == task = "open" /\ answer = "none" /\ page = "up"
                /\ answer' = (IF worker = "live" THEN "heard" ELSE "unheard")
                /\ UNCHANGED <<task, docpr, worker, ws, page>>

\* handler: (proposed) the tick resumes a fresh worker from the pushed branch; it drains the page's pending sends
Resume == Mode = "proposed" /\ task = "open" /\ worker = "gone"
          /\ worker' = "live" /\ ws' = "present"
          /\ answer' = (IF answer = "unheard" THEN "heard" ELSE answer)
          /\ UNCHANGED <<task, docpr, page>>

\* handler: bin/dispatch#end_sessions (merged and closed), the owner's Close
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
