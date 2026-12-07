---- MODULE TickFix ----
\* A tick error that names a factory task T whose PR changes the failing code.
\* outside: bin/dispatch#tick_task - which task the error hits; modelled as the constant Blocks
\* outside: bin/dispatch#failed - files through fixes.check; the hold itself is fixes.check and fixes.sweep
\* outside: bin/dispatch#sweep_holds - calls fixes.sweep each tick and files what it returns
EXTENDS Naturals
CONSTANTS Mode, MaxAge
VARIABLES t, loaded, issue, age, real, blocks
vars == <<t, loaded, issue, age, real, blocks>>

Init == /\ t = "building" /\ loaded = FALSE /\ issue = "none" /\ age = 0
        /\ real \in BOOLEAN   \* does the error survive T's merge?
        /\ blocks \in BOOLEAN \* does the error stop T itself from merging?

Hold == Mode # "today"
Cap == Mode = "proposed"

\* handler: dispatcher/fixes.py#check, dispatcher/fixes.py#hold_for
ErrorRaised == /\ issue = "none" /\ ~(loaded /\ ~real)
               /\ issue' = (IF Hold /\ (t = "building" \/ (t = "merged" /\ ~loaded)) THEN "held" ELSE "filed")
               /\ UNCHANGED <<t, loaded, age, real, blocks>>
\* handler: bin/dispatch#tick_task
TMerges == /\ t = "building" /\ ~blocks /\ t' = "merged" /\ UNCHANGED <<loaded, issue, age, real, blocks>>
TCloses == /\ t = "building" /\ t' = "closed" /\ UNCHANGED <<loaded, issue, age, real, blocks>>
\* handler: dispatcher/host.py#running_code
Reload == /\ t = "merged" /\ ~loaded /\ loaded' = TRUE /\ UNCHANGED <<t, issue, age, real, blocks>>
\* time passing: no code
HourPasses == /\ issue = "held" /\ t = "building" /\ age < MaxAge - 1 /\ age' = age + 1
              /\ UNCHANGED <<t, loaded, issue, real, blocks>>
\* the hold runs out: with the cap the issue files; without it the hold just goes on
\* handler: dispatcher/fixes.py#sweep, dispatcher/fixes.py#decide
CapReached == /\ issue = "held" /\ t = "building" /\ age = MaxAge - 1 /\ age' = MaxAge
              /\ issue' = (IF Cap THEN "filed" ELSE "held") /\ UNCHANGED <<t, loaded, real, blocks>>
\* handler: dispatcher/fixes.py#check, dispatcher/fixes.py#sweep, dispatcher/fixes.py#decide
RepeatAfter == /\ issue = "held" /\ ((loaded /\ real) \/ t = "closed")
               /\ issue' = "filed" /\ UNCHANGED <<t, loaded, age, real, blocks>>
\* handler: dispatcher/fixes.py#sweep, dispatcher/fixes.py#decide
QuietAfter == /\ issue = "held" /\ loaded /\ ~real
              /\ issue' = "dropped" /\ UNCHANGED <<t, loaded, age, real, blocks>>
Done == /\ (issue \in {"filed", "dropped"} \/ (issue = "none" /\ (loaded \/ t = "closed"))) /\ UNCHANGED vars

Next == ErrorRaised \/ TMerges \/ TCloses \/ Reload \/ HourPasses \/ CapReached \/ RepeatAfter \/ QuietAfter \/ Done

\* Rules
NoDeadFix == (issue = "filed") => (real \/ t = "closed" \/ blocks \/ age = MaxAge)
NoEndlessHold == ~(issue = "held" /\ age = MaxAge)
====
