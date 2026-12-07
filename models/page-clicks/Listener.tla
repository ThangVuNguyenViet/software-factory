---- MODULE Listener ----
\* An owner's click on a review page before #717: a listener process per page (dispatch review-serve) handles it; the tick restarts
\* the listener only when os.kill(pid, 0) says it is gone, and a listener that exited stays a zombie of the loop, which says alive.
EXTENDS Naturals
VARIABLES saved, listener, handled, carried
vars == <<saved, listener, handled, carried>>

Init == saved = FALSE /\ listener = "running" /\ handled = FALSE /\ carried = 0

OwnerClicks == ~saved /\ saved' = TRUE /\ UNCHANGED <<listener, handled, carried>>

\* handler: bin/dispatch#review_serve, dispatcher/reviewsession.py#run
ListenerHandles == listener = "running" /\ saved /\ ~handled /\ handled' = TRUE /\ carried' = 1 /\ UNCHANGED <<saved, listener>>

\* the loop re-execs on new code; Popen's record is gone, so nothing reaps the exited listener
ListenerExits == listener = "running" /\ listener' = "zombie" /\ UNCHANGED <<saved, handled, carried>>

\* a listener that exits while the loop that started it still holds its record is reaped: the tick sees it gone
ListenerDies == listener = "running" /\ listener' = "gone" /\ UNCHANGED <<saved, handled, carried>>

\* handler: dispatcher/reviewsession.py#ensure (os.kill(pid, 0) succeeds on a zombie, so a zombie is never replaced)
TickRestarts == listener = "gone" /\ listener' = "running" /\ UNCHANGED <<saved, handled, carried>>

Done == (handled \/ listener = "zombie") /\ UNCHANGED vars

Next == OwnerClicks \/ ListenerHandles \/ ListenerExits \/ ListenerDies \/ TickRestarts \/ Done
Spec == Init /\ [][Next]_vars /\ SF_vars(TickRestarts) /\ WF_vars(ListenerHandles) /\ WF_vars(OwnerClicks)

AnswerCarriedOutOnce == carried <= 1
EverySavedClickIsHandled == saved ~> handled
====
