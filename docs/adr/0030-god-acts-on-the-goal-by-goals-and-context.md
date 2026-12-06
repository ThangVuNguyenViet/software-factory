---
status: accepted
date: 2026-12-07
decided-by: owner (7 Dec 2026, #682 grill round 1)
---

# GOD acts on the owner's goal: goals and context in its prompt, tools that say who can act, no reply rule

On 7 Dec the owner said the localhost pages were dead. GOD read one item, answered "I can't restart those servers: I have no shell", then sent the same message to the first worker of 22 tasks without reading which were alive: 4 sends were refused and 2 started new workers by accident. The owner: "you should've been able to give judgement and do this ... do we need another rule? or how can we prompt engineer that the GOD bot should understand the requirement & act smartly?"

Decided (owner accepted the recommendation on all three, round 1):

1. **The goal is the outcome.** For "the pages are dead" GOD aims at every waiting page reachable again, and reports per page: back, coming back (who, by when), or blocked (why). A diagnosis list or a ticket alone is not done.
2. **Goals and context, not a hard rule.** The fix is a paragraph in SOUL.md on acting on the goal (the facts to read before saying "can't", who to hand each part to), worked examples, and tool fixes: SOUL and the allowed verbs agree, and every denial names who can do it. Rejected: a code check that sends back a reply saying "can't" without fact-reading calls (kept as the fallback if the replay test fails); prompt only, without tool changes (the transcript shows the prompt sent GOD to verbs its tool refuses).
3. **A dead page comes back through plain code.** The dispatcher gets a pages step: it checks every waiting page's address and restarts a dead one from its saved session on its machine, reopening it in Chrome in the background. GOD may run it on the owner's word; the tick runs it too. Rejected: GOD asking each worker to re-serve (a message to a finished worker starts a new one); tick only (the owner could not ask for it).

Why: the owner's 6 Dec rule, judgement over rules: code keeps only hard rules, the model gets goals and context. Research: docs/research/god-act-on-goal-261207.md (Anthropic's "right altitude", default-to-action, errors that name the next move; OpenAI's persistence block).

Round 2 (owner accepted all four, 7 Dec 2026):

4. GOD's dispatch tool allows the verbs its SOUL names (sessions, route, session, file-change) and the new `pages`; gates, approve, merge and tick stay refused.
5. The wording in docs/design/682-god-act-on-goal-design.md (SOUL paragraph, two worked examples, SYSTEM.md's first line, denials naming the next move).
6. A replay bench kind `act` (three of the owner's requests, 5 runs, pass 4/5) decides; Haiku first, Sonnet if it fails, the switch filed as a ticket with both scores.
7. Code guard: GOD's orca tool refuses a send to a finished worker (no doubled sessions, a hard rule).
