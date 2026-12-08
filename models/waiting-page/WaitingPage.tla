---- MODULE WaitingPage ----
\* One owner page at a gate (a grill page served on brother-vm, reached from the Mac through a tunnel), its line on the waiting list
\* and its item in Orca's Needs you, while the machine that serves it drops off the network and comes back (sf#764, design doc
\* docs/page-keeper-verification-721-design.md, ticket 1). On 7 Dec 2026 03:04-04:06 brother-vm's 14 pages left the waiting list
\* and Needs you planned to close their items: a tick whose task's machine did not answer listed nothing for it.
\* Mode "today" is the flow before sf#764 (it breaks both listing rules), "proposed" the flow after (it holds them): today.cfg and
\* WaitingPage.cfg. Checked, tied to the code and replayed by tests/test_waiting_page_model.py.
\* Each action names the code it stands for; `statechart handlers` fails on a function that writes the waiting list or what a tick
\* keeps of it and is in neither a handler nor an `outside` line.
\* Left out: a Mac page (its machine is the Mac, which never drops off for itself), a review page (served by the tick's own review
\* server, sf#765), the first minute a worker gets to start its own page, and ask pages (they live on the Mac's ask server).
\* outside: dispatcher/askpage.py#add_page - a page a session registers; it is listed until its session finishes, whatever the network does
\* outside: bin/dispatch#required_checks - a CI-down line (sf#878) with no page behind it, like the machine outage line: it is rebuilt each tick while the check cannot run
\* MachineDrops, MachineBack and OwnerAnswers have no handler: the network, and grill-with-ui's server.mjs (Send to Agent).
EXTENDS TLC
CONSTANT Mode            \* "today" or "proposed"
VARIABLES machine, page, listed, reachable, needs, answered
vars == <<machine, page, listed, reachable, needs, answered>>

Init == machine = "up" /\ page = "up" /\ listed = TRUE /\ reachable = TRUE /\ needs = TRUE /\ answered = FALSE

\* brother-vm's Wi-Fi or cloudflared drops: ssh from the Mac fails and the tunnel to the page dies with it
MachineDrops == machine = "up" /\ machine' = "down" /\ page' = "dead" /\ UNCHANGED <<listed, reachable, needs, answered>>

MachineBack == machine = "down" /\ machine' = "up" /\ UNCHANGED <<page, listed, reachable, needs, answered>>

\* the tick runs the task at its gate and writes the waiting list. Its machine down, the tick fails before the gate's line (Orca on
\* the machine does not answer, or the tunnel to open the page fails): today it lists nothing for the task, proposed it keeps the
\* task's line from before, marked unreachable.
\* handler: bin/dispatch#tick, bin/dispatch#tick_task, bin/dispatch#open_for_owner, bin/dispatch#gate_line, bin/dispatch#still_listed, bin/dispatch#keep_listed, dispatcher/askpage.py#write_waiting
TickLists == ~answered
             /\ (IF machine = "up" THEN listed' = TRUE /\ reachable' = TRUE
                 ELSE IF Mode = "today" THEN listed' = FALSE /\ UNCHANGED reachable
                 ELSE listed' = TRUE /\ reachable' = FALSE)
             /\ UNCHANGED <<machine, page, needs, answered>>

\* the owner answered: the task leaves its gate, and the tick lists nothing for it
\* handler: bin/dispatch#tick
TickPasses == answered /\ listed /\ listed' = FALSE /\ UNCHANGED <<machine, page, reachable, needs, answered>>

\* the page keeper probes every listed page; it reopens the tunnel and serves the session again when its machine answers
\* handler: dispatcher/pagekeeper.py#keep, dispatcher/pagekeeper.py#keep_one, bin/dispatch#keep_pages
KeeperReserves == listed /\ page = "dead" /\ machine = "up" /\ page' = "up" /\ reachable' = TRUE
                  /\ UNCHANGED <<machine, listed, needs, answered>>

\* the same pass when the machine does not answer: ssh fails, the page stays dead and is marked unreachable; tried again next tick
\* handler: dispatcher/pagekeeper.py#keep, dispatcher/pagekeeper.py#keep_one, bin/dispatch#keep_pages
KeeperFails == listed /\ page = "dead" /\ machine = "down" /\ reachable /\ reachable' = FALSE
               /\ UNCHANGED <<machine, page, listed, needs, answered>>

\* GOD's router mirrors the waiting list into Needs you: an item opens for a listed page and closes for one that left the list
\* handler: dispatcher/needsyou.py#plan, dispatcher/needsyou.py#applied
NeedsYouSync == needs # listed /\ needs' = listed /\ UNCHANGED <<machine, page, listed, reachable, answered>>

\* Send to Agent on the page, from the open Chrome tab or the waiting list's link
OwnerAnswers == ~answered /\ page = "up" /\ answered' = TRUE /\ UNCHANGED <<machine, page, listed, reachable, needs>>

Done == answered /\ ~listed /\ ~needs /\ UNCHANGED vars

Next == MachineDrops \/ MachineBack \/ TickLists \/ TickPasses \/ KeeperReserves \/ KeeperFails \/ NeedsYouSync \/ OwnerAnswers \/ Done

Spec == Init /\ [][Next]_vars /\ WF_vars(MachineBack) /\ WF_vars(TickLists) /\ WF_vars(TickPasses) /\ SF_vars(KeeperReserves)
        /\ WF_vars(NeedsYouSync)

\* Rules the owner agreed to (#721 grill, q2 = A, 7 Dec 2026: a page stays listed while its machine is down)
ListedUntilAnswered == ~answered => listed
NeedsYouUntilAnswered == ~answered => needs
PageComesBack == [](~answered /\ page = "dead" => <>(page = "up" \/ answered))
====
