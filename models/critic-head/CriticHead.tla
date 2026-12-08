---- MODULE CriticHead ----
\* One PR version (head) of a build on a machine, from the critic decision to the merge (sf#698, carehub#1216 q2 A, owner 6 Dec 2026:
\* "Check first: refuse before writing anything when a tool is missing, naming the fix (run sf-install); a second run on the same PR
\* version shows the first decision and changes nothing"). Proposed = FALSE is the code before sf#698 (today.cfg, three rules break).
\* outside: bin/dispatch#main - worker-done and the review page step is not modelled; the merge stands for it.
\* outside: bin/critic-decide#second_critic - the second critic after a Must-Fix push is decided per fix head, by code (its own EXISTS).
EXTENDS Naturals
CONSTANT Proposed
VARIABLES tools, decision, records, critic, shouldFix, merged, refused
vars == <<tools, decision, records, critic, shouldFix, merged, refused>>

Init == /\ tools \in {"present", "missing"}
        /\ decision = "none" /\ records = 0 /\ critic = "none"
        /\ shouldFix = "none" /\ merged = FALSE /\ refused = FALSE

\* handler: bin/critic-decide#main, bin/critic-decide#preflight
Decide == /\ ~merged /\ critic = "none"
          /\ IF Proposed
               THEN IF tools = "missing"
                      THEN /\ refused' = TRUE /\ UNCHANGED <<tools, decision, records, critic, shouldFix, merged>>
                      ELSE /\ records = 0 /\ decision' = "big" /\ records' = 1 /\ critic' = "running" /\ refused' = FALSE
                           /\ UNCHANGED <<tools, shouldFix, merged>>
               ELSE /\ decision' = "big" /\ records' = records + 1 /\ refused' = FALSE
                    /\ critic' = IF tools = "missing" THEN "none" ELSE "running"
                    /\ UNCHANGED <<tools, shouldFix, merged>>

\* handler: bin/sf-install#main, dispatcher/install.py#local_main, dispatcher/install.py#worker_tool_items
Install == /\ tools = "missing" /\ (Proposed => refused) /\ (~Proposed => records >= 1)
           /\ tools' = IF Proposed THEN "present" ELSE "critic-only"   \* by hand before sf#697: the critic's script copied, the old dispatch kept
           /\ UNCHANGED <<decision, records, critic, shouldFix, merged, refused>>

\* The critic reports and the worker files its Should-Fix list.
\* handler: god/worker/review-gate.mjs#cmdVerify, bin/dispatch#should_fix
FileShouldFix == /\ critic = "running" /\ shouldFix = "none" /\ critic' = "reported"
                 /\ shouldFix' = IF tools = "present" THEN "filed" ELSE "on-issue"
                 /\ UNCHANGED <<tools, decision, records, merged, refused>>

Merge == /\ ~merged /\ critic = "reported" /\ shouldFix # "none" /\ merged' = TRUE
         /\ UNCHANGED <<tools, decision, records, critic, shouldFix, refused>>

Done == merged /\ UNCHANGED vars

Bound == records <= 2
Next == Decide \/ Install \/ FileShouldFix \/ Merge \/ Done

OneDecision == records <= 1
LoudNoCritic == (decision = "big" /\ critic = "none") => tools # "missing"
ListFiled == merged => shouldFix = "filed"
====
