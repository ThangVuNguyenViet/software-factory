---- MODULE Clicks ----
\* An owner's click on a review page after #717: the page server saves it and runs the session's hook; the tick is the backstop.
\* outside: dispatcher/askgrill.py#pump - the one-question pages take the same steps (askgrill.pump under the same session lock)
\* outside: dispatcher/reviewsession.py#_mark_handled - a click after the answer: marked handled, nothing carried out (Pending test)
\* outside: dispatcher/reviewsession.py#_record_answer - part of the handler's last step
\* outside: dispatcher/askgrill.py#_pump - the ask page's version of the handler's steps
\* (not checked here) grill-with-ui server.mjs, another repo, - saves the click to events.jsonl and runs on-send.json's argv; its own tests cover it
EXTENDS Naturals
\* #717's model before 087f38e, a fixture of tests/test_model_red_twins.py: carried is capped at 1, so its twin (a carry-out
\* that runs again) cannot break AnswerCarriedOutOnce.
CONSTANT Red
VARIABLES saved, server, runner, acted, carried, handled
vars == <<saved, server, runner, acted, carried, handled>>

Init == saved = FALSE /\ server = "up" /\ runner = "none" /\ acted = FALSE /\ carried = 0 /\ handled = FALSE

\* handler: dispatcher/reviewsession.py#events
OwnerClicks == server = "up" /\ ~saved /\ saved' = TRUE /\ UNCHANGED <<server, runner, acted, carried, handled>>

\* handler: bin/dispatch#page_event, dispatcher/reviewsession.py#handle_pending
HookRuns == server = "up" /\ saved /\ ~handled /\ runner = "none" /\ runner' = "hook" /\ UNCHANGED <<saved, server, acted, carried, handled>>

\* handler: bin/dispatch#handle_clicks, bin/dispatch#tick
TickRuns == saved /\ ~handled /\ runner = "none" /\ runner' = "tick" /\ UNCHANGED <<saved, server, acted, carried, handled>>

\* handler: dispatcher/reviewsession.py#handle, bin/dispatch#answer_review
CarryOut == runner /= "none" /\ (~acted \/ Red = "AnswerCarriedOutOnce") /\ acted' = TRUE /\ carried' = (IF carried = 0 THEN 1 ELSE carried)
            /\ UNCHANGED <<saved, server, runner, handled>>

\* handler: dispatcher/reviewsession.py#_handle_pending
MarkHandled == runner /= "none" /\ acted /\ handled' = TRUE /\ runner' = "none" /\ acted' = FALSE /\ UNCHANGED <<saved, server, carried>>

HookCrashes == runner = "hook" /\ runner' = "none" /\ acted' = FALSE /\ UNCHANGED <<saved, server, carried, handled>>

\* handler: dispatcher/reviewsession.py#kill_server, dispatcher/reviewsession.py#reap
ServerStops == server = "up" /\ server' = "down" /\ UNCHANGED <<saved, runner, acted, carried, handled>>

\* handler: dispatcher/reviewsession.py#ensure, dispatcher/reviewsession.py#start_server
ServerStarts == server = "down" /\ server' = "up" /\ UNCHANGED <<saved, runner, acted, carried, handled>>

Done == handled /\ runner = "none" /\ UNCHANGED vars

Next == OwnerClicks \/ HookRuns \/ TickRuns \/ CarryOut \/ MarkHandled \/ HookCrashes \/ ServerStops \/ ServerStarts \/ Done

\* the tick tries every minute, so it gets the session whenever the lock is free infinitely often (strong fairness);
\* the hook may crash any number of times and the server may stop and start any number of times
Spec == Init /\ [][Next]_vars /\ SF_vars(TickRuns) /\ WF_vars(CarryOut) /\ WF_vars(MarkHandled)

AnswerCarriedOutOnce == carried <= 1
HandledMeansCarriedOut == handled => carried = 1
EverySavedClickIsHandled == saved ~> handled
====
