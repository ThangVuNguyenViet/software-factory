---- MODULE Clicks ----
\* An owner's click on a review page after #717: the page server saves it and runs the session's hook; the tick is the backstop.
\* outside: dispatcher/askgrill.py#pump - the one-question pages take the same steps (askgrill.pump under the same session lock)
\* outside: dispatcher/reviewsession.py#_mark_handled - a click after the answer: marked handled, nothing carried out (Pending test)
\* outside: dispatcher/reviewsession.py#_record_answer - part of the handler's last step
\* outside: dispatcher/askgrill.py#_pump - the ask page's version of the handler's steps
\* The answer modelled is Merge: carrying it out is the approval (atGate: the task waits for it), and answer_review records it only
\* when the task is still at the gate without approved:merge, so a crash after the carry-out and a second run record nothing again.
\* Not modelled: Send back and Hold. A crash inside their carry-out (between the note to the worker and the move, or after the Hold
\* comment) and a second run repeat that message once; the task moves once.
\* (not checked here) grill-with-ui server.mjs, another repo, - saves the click to events.jsonl and runs on-send.json's argv; its own tests cover it
EXTENDS Naturals
\* Red: the name of the rule whose guard is taken out ("none" in the checked config). Each red/<Rule>.cfg sets it, and
\* tests/test_model_red_twins.py checks that TLC then reports that rule broken (ADR 0034: a rule no twin breaks proves nothing).
CONSTANT Red
VARIABLES saved, server, runner, acted, carried, handled, atGate
vars == <<saved, server, runner, acted, carried, handled, atGate>>

Init == saved = FALSE /\ server = "up" /\ runner = "none" /\ acted = FALSE /\ carried = 0 /\ handled = FALSE /\ atGate = TRUE

\* handler: dispatcher/reviewsession.py#events
OwnerClicks == server = "up" /\ ~saved /\ saved' = TRUE /\ UNCHANGED <<server, runner, acted, carried, handled, atGate>>

\* handler: bin/dispatch#page_event, dispatcher/reviewsession.py#handle_pending
HookRuns == server = "up" /\ saved /\ ~handled /\ runner = "none" /\ runner' = "hook" /\ UNCHANGED <<saved, server, acted, carried, handled, atGate>>

\* handler: bin/dispatch#handle_clicks, bin/dispatch#tick
TickRuns == saved /\ ~handled /\ runner = "none" /\ runner' = "tick" /\ UNCHANGED <<saved, server, acted, carried, handled, atGate>>

\* handler: dispatcher/reviewsession.py#handle, bin/dispatch#answer_review
\* every carry-out is counted; a task already off the gate is refused (answer_review: "no longer waiting for a merge answer")
CarryOut == runner /= "none" /\ ~acted /\ acted' = TRUE
            /\ carried' = (IF atGate \/ Red = "AnswerCarriedOutOnce" THEN carried + 1 ELSE carried) /\ atGate' = FALSE
            /\ UNCHANGED <<saved, server, runner, handled>>

\* handler: dispatcher/reviewsession.py#_handle_pending
MarkHandled == runner /= "none" /\ (acted \/ Red = "HandledMeansCarriedOut") /\ handled' = TRUE /\ runner' = "none" /\ acted' = FALSE /\ UNCHANGED <<saved, server, carried, atGate>>

HookCrashes == runner = "hook" /\ runner' = "none" /\ acted' = FALSE /\ UNCHANGED <<saved, server, carried, handled, atGate>>

\* handler: dispatcher/reviewsession.py#kill_server, dispatcher/reviewsession.py#reap
ServerStops == server = "up" /\ server' = "down" /\ UNCHANGED <<saved, runner, acted, carried, handled, atGate>>

\* handler: dispatcher/reviewsession.py#ensure, dispatcher/reviewsession.py#start_server
ServerStarts == server = "down" /\ server' = "up" /\ UNCHANGED <<saved, runner, acted, carried, handled, atGate>>

Done == handled /\ runner = "none" /\ UNCHANGED vars

Next == OwnerClicks \/ HookRuns \/ TickRuns \/ CarryOut \/ MarkHandled \/ HookCrashes \/ ServerStops \/ ServerStarts \/ Done

\* the tick tries every minute, so it gets the session whenever the lock is free infinitely often (strong fairness);
\* the hook may crash any number of times and the server may stop and start any number of times
Spec == Init /\ [][Next]_vars /\ SF_vars(TickRuns) /\ WF_vars(CarryOut) /\ WF_vars(MarkHandled)

AnswerCarriedOutOnce == carried <= 1
HandledMeansCarriedOut == handled => carried = 1
EverySavedClickIsHandled == saved ~> handled
====
