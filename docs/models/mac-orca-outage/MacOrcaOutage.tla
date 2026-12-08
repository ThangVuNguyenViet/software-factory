---- MODULE MacOrcaOutage ----
\* The dispatcher's ticks while the Orca app on the Mac stops answering (sf#864).
\* outside: bin/dispatch#housekeeping - its run-use error is only said, never filed
\* outside: bin/dispatch#tick_task - every task step is one "tick" here; the steps a task takes while Orca answers change nothing modelled
EXTENDS Naturals
CONSTANTS Red, Half   \* Red: "none" (proposed), "today" (the code on main and PR #869), "early", "repeat"; Half: ticks in 30 minutes
VARIABLES orca, downTicks, note, fixIssues, outageIssues, filedThis, quits
vars == <<orca, downTicks, note, fixIssues, outageIssues, filedThis, quits>>

Min(a, b) == IF a < b THEN a ELSE b

Init == orca = "up" /\ downTicks = 0 /\ note = FALSE /\ fixIssues = 0 /\ outageIssues = 0 /\ filedThis = FALSE /\ quits = 0

\* handler: dispatcher/workers.py#_orca
OrcaStops == orca = "up" /\ quits < 2 /\ orca' = "down" /\ downTicks' = 0 /\ quits' = quits + 1
             /\ UNCHANGED <<note, fixIssues, outageIssues, filedThis>>

\* handler: bin/dispatch#outages
OrcaBack == orca = "down" /\ orca' = "up" /\ downTicks' = 0 /\ filedThis' = FALSE
            /\ UNCHANGED <<note, fixIssues, outageIssues, quits>>

\* handler: bin/dispatch#tick, bin/dispatch#failed, dispatcher/fixes.py#tick_error, dispatcher/fixes.py#unreachable
TickWhileDown ==
  /\ orca = "down"
  /\ downTicks' = Min(downTicks + 1, Half)
  /\ IF Red = "today"
       THEN /\ IF ~note THEN note' = TRUE /\ UNCHANGED fixIssues ELSE fixIssues' = 1 /\ UNCHANGED note
            /\ UNCHANGED <<outageIssues, filedThis>>
       ELSE /\ UNCHANGED <<note, fixIssues>>
            /\ IF (Red = "early" \/ downTicks + 1 >= Half) /\ (Red = "repeat" \/ ~filedThis) /\ outageIssues < 3
                 THEN outageIssues' = outageIssues + 1 /\ filedThis' = TRUE
                 ELSE UNCHANGED <<outageIssues, filedThis>>
  /\ UNCHANGED <<orca, quits>>

Done == orca = "up" /\ quits = 2 /\ UNCHANGED vars

Next == OrcaStops \/ OrcaBack \/ TickWhileDown \/ Done

\* Rules
NoFixIssue == fixIssues = 0
NoResumeNote == ~note
FiledOnlyAfterHalfHour == filedThis => downTicks >= Half
OneOutageIssueEach == outageIssues <= quits
====
