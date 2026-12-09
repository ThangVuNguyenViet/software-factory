---- MODULE StopReport ----
\* How the dispatcher reads Orca's "Worker stopped without reporting" mail for one worker (sf#877).
\* outside: dispatcher/askrelay.py#relay - the loop's mail path runs the same verdict as the router path
\* outside: dispatcher/fixes.py#classify - other failure kinds (network, provider) keep their own rules
\* outside: bin/dispatch#handle - the loop's on_escalation, the relay path's FileFix (replayed in tests/test_stop_of_gods_worker.py)
\* outside: bin/dispatch#tick - a tick error, not a stop report
\* outside: bin/dispatch#tick_task - a stuck prompt seen by the tick, not a stop report
EXTENDS Naturals
CONSTANT Owned, Red        \* "None" = the proposal; "Today" = today's code; "Drop" / "NoNote" = red twins
VARIABLES owned, phase, asked, noted, outcome, askedDespiteNote
vars == <<owned, phase, asked, noted, outcome, askedDespiteNote>>

Init == /\ owned \in Owned
        /\ phase = "working" /\ asked = FALSE /\ noted = FALSE /\ outcome = "none" /\ askedDespiteNote = FALSE

\* handler: dispatcher/askrelay.py#note_status
SendsWaitingNote == phase = "working" /\ ~noted /\ noted' = TRUE /\ phase' = "waiting"
                    /\ UNCHANGED <<owned, asked, outcome, askedDespiteNote>>
\* handler: bin/dispatch#event_one
EndsTurnSilently == phase = "working" /\ ~noted /\ phase' = "stopped" /\ UNCHANGED <<owned, asked, noted, outcome, askedDespiteNote>>
\* handler: dispatcher/askrelay.py#stop_verdict
StopAfterNote == phase = "waiting" /\ phase' = (IF Red = "NoNote" THEN "stopped" ELSE "working")
                 /\ UNCHANGED <<owned, asked, noted, outcome, askedDespiteNote>>
\* handler: dispatcher/askrelay.py#ask_stopped
AskOnce == phase = "stopped" /\ ~asked /\ (owned \/ Red \notin {"Today", "Drop"})
           /\ asked' = TRUE /\ askedDespiteNote' = noted /\ phase' = "working" /\ UNCHANGED <<owned, noted, outcome>>
\* handler: bin/dispatch#failed
FileFix == phase = "stopped" /\ ((asked /\ owned) \/ (~owned /\ Red = "Today"))
           /\ outcome' = "fixfiled" /\ phase' = "ended" /\ UNCHANGED <<owned, asked, noted, askedDespiteNote>>
\* handler: bin/dispatch#event_one
ToGod == phase = "stopped" /\ asked /\ ~owned /\ Red = "None"
         /\ outcome' = "togod" /\ phase' = "ended" /\ UNCHANGED <<owned, asked, noted, askedDespiteNote>>
DropIt == phase = "stopped" /\ ~owned /\ Red = "Drop"
          /\ outcome' = "dropped" /\ phase' = "ended" /\ UNCHANGED <<owned, asked, noted, askedDespiteNote>>
\* handler: bin/dispatch#event_one
SendsWorkerDone == phase = "working" /\ phase' = "done" /\ UNCHANGED <<owned, asked, noted, outcome, askedDespiteNote>>
Finished == phase \in {"done", "ended"} /\ UNCHANGED vars

Next == SendsWaitingNote \/ EndsTurnSilently \/ StopAfterNote \/ AskOnce \/ FileFix \/ ToGod \/ DropIt \/ SendsWorkerDone \/ Finished

NoFixForGodsWorker == ~owned => outcome # "fixfiled"
NoteMeansNoNews == ~askedDespiteNote /\ (noted => outcome = "none")
NoStopLost == outcome # "dropped"
AskFirst == outcome \in {"fixfiled", "togod"} => asked
====
