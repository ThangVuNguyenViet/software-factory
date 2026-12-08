---------------------------- MODULE StopHandling ----------------------------
\* A worker's turn stops; what the dispatcher does with it (sf#881, ADR 0043). One worker on one machine.
\* The world (not code in this repo): pi-multiprovider lib/index.js#defaultDisposition - the AI account refusing or coming back is the world, not the factory
\* The world: Orca - Orca mails "Worker stopped without reporting" for every stop; the model starts from that mail
\* outside: dispatcher/askrelay.py#note_asked - the 6-hour memory of an ask; the model forgets the ask once the worker carries on
\* Bounds: ticks counts 15-minute resumes up to MaxTicks (the line goes up at 2, i.e. 30 minutes); resumes have no end past it.
EXTENDS Naturals

CONSTANTS Mode, MaxTicks, Red   \* Mode: "today" (the code before sf#881) or "proposed"; Red names the rule a red twin breaks, else "none"

VARIABLES worker, account, mail, why, disp, ticks, line
vars == <<worker, account, mail, why, disp, ticks, line>>

\* worker: working | stopped | done.  mail: the stop report in flight: none | refused | silent.
\* why: the stop the dispatcher last acted on.  disp: idle | asked | waiting (for the account) | filedFix.
Init == /\ worker = "working" /\ account = "up" /\ mail = "none" /\ why = "none"
        /\ disp = "idle" /\ ticks = 0 /\ line = FALSE

\* world
AccountRefuses == account = "up" /\ account' = "down" /\ UNCHANGED <<worker, mail, why, disp, ticks, line>>
AccountBack == account = "down" /\ account' = "up" /\ UNCHANGED <<worker, mail, why, disp, ticks, line>>

\* the worker
WorkerHitsRefusal == worker = "working" /\ account = "down" /\ mail = "none"
    /\ worker' = "stopped" /\ mail' = "refused" /\ UNCHANGED <<account, why, disp, ticks, line>>
WorkerStopsSilently == worker = "working" /\ account = "up" /\ mail = "none" /\ disp = "idle"
    /\ worker' = "stopped" /\ mail' = "silent" /\ UNCHANGED <<account, why, disp, ticks, line>>
WorkerFinishes == worker = "working" /\ account = "up" /\ mail = "none" /\ disp = "idle"
    /\ worker' = "done" /\ UNCHANGED <<account, mail, why, disp, ticks, line>>
AskedWorkerCarriesOn == disp = "asked" /\ worker = "stopped" /\ mail = "none" /\ account = "up"
    /\ worker' = "working" /\ disp' = "idle" /\ UNCHANGED <<account, mail, why, ticks, line>>
AskedWorkerStopsAgain == disp = "asked" /\ worker = "stopped" /\ mail = "none"
    /\ mail' = (IF account = "down" THEN "refused" ELSE "silent") /\ UNCHANGED <<worker, account, why, disp, ticks, line>>

\* handler: bin/dispatch#event_one, dispatcher/askrelay.py#stop_verdict, dispatcher/askrelay.py#ask_stopped, dispatcher/fixes.py#classify, bin/dispatch#failed, dispatcher/refusal.py#note, dispatcher/askrelay.py#relay, bin/dispatch#file_escalation
DispatcherReadsStop == mail # "none"
    /\ mail' = "none"
    /\ why' = (IF mail = "refused" THEN "account" ELSE "silent")
    /\ UNCHANGED <<worker, account>>
    /\ (IF Mode = "proposed" /\ mail = "refused"
        THEN disp' = "waiting" /\ UNCHANGED <<ticks, line>>
        ELSE disp' = (IF disp = "asked" THEN "filedFix" ELSE "asked") /\ ticks' = 0 /\ line' = FALSE)

\* handler: bin/dispatch#refusal_turn, dispatcher/refusal.py#due, dispatcher/refusal.py#resumed, dispatcher/refusal.py#lines, bin/dispatch#refusal_lines, bin/dispatch#tick
TickResumes == disp = "waiting" /\ worker = "stopped" /\ mail = "none"
    /\ ticks' = (IF ticks < MaxTicks THEN ticks + 1 ELSE ticks)
    /\ line' = (ticks' >= (IF Red = "LineAfterHalfHour" THEN 1 ELSE 2))   \* the red twin lists the machine after 15 minutes
    /\ worker' = (IF account = "up" THEN "working" ELSE "stopped")
    /\ mail' = (IF account = "down" THEN "refused" ELSE "none")
    /\ UNCHANGED <<account, why, disp>>

\* handler: bin/dispatch#refusal_turn, bin/dispatch#event_one, dispatcher/askrelay.py#relay, dispatcher/refusal.py#cleared
WaitEnds == disp = "waiting" /\ worker = "working" /\ mail = "none"
    /\ disp' = "idle" /\ why' = "none" /\ ticks' = 0 /\ line' = FALSE /\ UNCHANGED <<worker, account, mail>>

Done == (worker = "done" \/ disp = "filedFix") /\ UNCHANGED vars

Next == AccountRefuses \/ AccountBack \/ WorkerHitsRefusal \/ WorkerStopsSilently \/ WorkerFinishes
     \/ AskedWorkerCarriesOn \/ AskedWorkerStopsAgain \/ DispatcherReadsStop \/ TickResumes \/ WaitEnds \/ Done

\* Rules
\* A factory fix with its own design session is filed only for a worker that stopped by itself, never for an account refusal.
NoFixForAccountRefusal == disp = "filedFix" => why = "silent"
\* A worker whose account refuses is never asked "are you waiting?": it cannot answer.
NoAskWhileRefused == disp = "asked" => why # "account"
\* The owner's line is up exactly while a refused worker has waited 30 minutes (two 15-minute resumes) or more.
LineAfterHalfHour == line <=> (disp = "waiting" /\ ticks >= 2)

Constraint == TRUE
=============================================================================
