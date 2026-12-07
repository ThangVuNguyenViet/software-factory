---- MODULE RedCheck ----
\* One Red slice of `bin/dispatch test-evidence`: the test runs at the commit that added it, then at the PR head.
\* outside: dispatcher/redcheck.py#runner_missing - a missing runner is a note, not a verdict; unchanged by sf#809
\* outside: dispatcher/redcheck.py#adding_commit - finding the commit happens before the slice starts
EXTENDS Naturals
CONSTANT Fixed       \* FALSE = today's code (the red twin of every rule), TRUE = the proposed check
VARIABLES phase, verdict, why, redFrom, headRun, leftover, reruns
vars == <<phase, verdict, why, redFrom, headRun, leftover, reruns>>

Init == phase = "at_commit" /\ verdict = "none" /\ why = "none" /\ redFrom = "none" /\ headRun = "none"
     /\ leftover = FALSE /\ reruns = 0

\* handler: dispatcher/redcheck.py#check
FailsOnBehaviour == phase = "at_commit" /\ phase' = "at_head" /\ redFrom' = "failure"
     /\ UNCHANGED <<verdict, why, headRun, leftover, reruns>>
\* handler: dispatcher/redcheck.py#check
PassesAtCommit == phase = "at_commit" /\ phase' = "done" /\ verdict' = "problem" /\ why' = "never_red"
     /\ UNCHANGED <<redFrom, headRun, leftover, reruns>>
\* handler: dispatcher/redcheck.py#check
FailsOnImport == phase = "at_commit" /\ phase' = "done" /\ verdict' = "problem" /\ why' = "wrong_reason"
     /\ UNCHANGED <<redFrom, headRun, leftover, reruns>>
\* handler: dispatcher/redcheck.py#sh, dispatcher/redcheck.py#check
TimesOutAtCommit == phase = "at_commit"
   /\ leftover' = (leftover \/ ~Fixed)          \* today only the direct child is killed
   /\ UNCHANGED headRun
   /\ IF ~Fixed THEN phase' = "at_head" /\ redFrom' = "timeout" /\ UNCHANGED <<verdict, why, reruns>>
      ELSE IF reruns = 0 THEN reruns' = 1 /\ UNCHANGED <<phase, verdict, why, redFrom>>
      ELSE phase' = "done" /\ verdict' = "problem" /\ why' = "timed_out" /\ UNCHANGED <<redFrom, reruns>>

\* handler: dispatcher/redcheck.py#check
PassesAtHead == phase = "at_head" /\ phase' = "done" /\ verdict' = "evidence" /\ headRun' = "pass"
     /\ UNCHANGED <<why, redFrom, leftover, reruns>>
\* handler: dispatcher/redcheck.py#check
FailsAtHead == phase = "at_head" /\ phase' = "done" /\ verdict' = "problem" /\ why' = "fails_at_head" /\ headRun' = "fail"
     /\ UNCHANGED <<redFrom, leftover, reruns>>
\* handler: dispatcher/redcheck.py#sh, dispatcher/redcheck.py#check
TimesOutAtHead == phase = "at_head" /\ headRun' = "timeout"
   /\ leftover' = (leftover \/ ~Fixed)
   /\ UNCHANGED redFrom
   /\ IF ~Fixed THEN phase' = "done" /\ verdict' = "problem" /\ why' = "fails_at_head" /\ UNCHANGED reruns
      ELSE IF reruns = 0 THEN reruns' = 1 /\ UNCHANGED <<phase, verdict, why>>
      ELSE phase' = "done" /\ verdict' = "problem" /\ why' = "timed_out" /\ UNCHANGED reruns

Done == phase = "done" /\ UNCHANGED vars

Next == FailsOnBehaviour \/ PassesAtCommit \/ FailsOnImport \/ TimesOutAtCommit
     \/ PassesAtHead \/ FailsAtHead \/ TimesOutAtHead \/ Done

\* A slice is evidence only when the test failed on its assertion at its own commit: a timed-out run never counts as red.
TimeoutNotRed == verdict = "evidence" => redFrom = "failure"
\* A run stopped at its time limit leaves no process of it running.
NoOrphans == ~leftover
\* A problem says "fails at the head" only when the test failed there, never when it ran out of time.
TimeoutNamed == why = "fails_at_head" => headRun = "fail"
====
