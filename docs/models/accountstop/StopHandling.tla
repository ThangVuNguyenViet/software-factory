---------------------------- MODULE StopHandling ----------------------------
\* A worker's turn stops; what the dispatcher does with it (sf#881).
\* outside: pi-multiprovider lib/index.js#defaultDisposition - the AI account refusing or coming back is the world, not the factory
\* outside: Orca orchestration - Orca mails "Worker stopped without reporting" for every stop; the model starts from that mail
EXTENDS Naturals

CONSTANTS Mode, MaxTries   \* Mode: "today" (the code on main) or "proposed"

VARIABLES worker, account, why, disp, tries
vars == <<worker, account, why, disp, tries>>

Init == /\ worker = "working" /\ account = "up" /\ why = "none"
        /\ disp = "idle" /\ tries = 0

\* world
AccountRefuses == account = "up" /\ account' = "down" /\ UNCHANGED <<worker, why, disp, tries>>
AccountBack == account = "down" /\ account' = "up" /\ UNCHANGED <<worker, why, disp, tries>>

\* the worker
WorkerHitsRefusal == worker = "working" /\ account = "down"
    /\ worker' = "stopped" /\ why' = "account" /\ UNCHANGED <<account, disp, tries>>
WorkerStopsSilently == worker = "working" /\ account = "up" /\ disp = "idle"
    /\ worker' = "stopped" /\ why' = "silent" /\ UNCHANGED <<account, disp, tries>>
WorkerFinishes == worker = "working" /\ account = "up"
    /\ worker' = "done" /\ UNCHANGED <<account, why, disp, tries>>

\* handler: bin/dispatch#event_one, dispatcher/askrelay.py#stop_verdict, dispatcher/fixes.py#classify
DispatcherReadsStop == worker = "stopped" /\ disp = "idle"
    /\ disp' = (IF Mode = "proposed" /\ why = "account" THEN "waitingRetry" ELSE "asked")
    /\ UNCHANGED <<worker, account, why, tries>>

\* handler: dispatcher/askrelay.py#ask_stopped
AskedWorkerCarriesOn == disp = "asked" /\ worker = "stopped" /\ account = "up"
    /\ worker' = "working" /\ disp' = "idle" /\ why' = "none" /\ UNCHANGED <<account, tries>>

\* handler: bin/dispatch#failed, dispatcher/fixes.py#file
AskedWorkerSilentAgain == disp = "asked" /\ worker = "stopped"
    /\ disp' = "filedFix" /\ UNCHANGED <<worker, account, why, tries>>

\* handler: bin/dispatch#failed (proposed: the resume waits for the account)
RetryFindsAccountBack == disp = "waitingRetry" /\ account = "up"
    /\ worker' = "working" /\ disp' = "idle" /\ why' = "none" /\ UNCHANGED <<account, tries>>
RetryFindsAccountDown == disp = "waitingRetry" /\ account = "down" /\ tries < MaxTries
    /\ tries' = tries + 1 /\ UNCHANGED <<worker, account, why, disp>>
RetriesRunOut == disp = "waitingRetry" /\ account = "down" /\ tries = MaxTries
    /\ disp' = "paged" /\ UNCHANGED <<worker, account, why, tries>>

Done == (worker = "done" \/ disp \in {"filedFix", "paged"}) /\ UNCHANGED vars

Next == AccountRefuses \/ AccountBack \/ WorkerHitsRefusal \/ WorkerStopsSilently \/ WorkerFinishes
     \/ DispatcherReadsStop \/ AskedWorkerCarriesOn \/ AskedWorkerSilentAgain
     \/ RetryFindsAccountBack \/ RetryFindsAccountDown \/ RetriesRunOut \/ Done

\* Rules
\* A factory fix with its own design session is filed only for a worker that stopped by itself, never for an account refusal.
NoFixForAccountRefusal == disp = "filedFix" => why = "silent"
\* A worker whose account refuses is never asked "are you waiting?": it cannot answer.
NoAskWhileRefused == disp = "asked" => why # "account"

Constraint == TRUE
=============================================================================
