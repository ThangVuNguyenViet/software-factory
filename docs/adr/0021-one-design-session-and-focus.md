---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 7)
---

# One design session; owner gates take the owner's focus; the review page has merge buttons

**One design session.** The owner asked: "with grill with ui, can the prototype spec, the review part before implementation, be merged into the grilling session?" (4 Dec 2026), and agreed to the recommendation. The grill, the prototype (UI work) and the spec review happen in one grill-with-ui page and one sitting. The last round shows the spec, plus the ticket breakdown for large work, as one question: Approve spec / Change / Hold. Approving records the grill, prototype and spec approvals at once; for large work it also files the tickets, and each ticket's primary thread starts after the grill. The owner touches a task twice: the design session and the review page. The dispatcher still refuses to pass each recorded approval (ADR 0001).

**Gates take focus, immediately.** The owner: "I expect them to should be able to take my focus when it comes to something it needs me", and "even the review page artifact should take my focus". The dispatcher, on the Mac, opens each page in the owner's default browser with `open <url>` the moment it is ready: the grill page (through an SSH tunnel for a VM thread) and the review page (after it is copied to the Mac). A worker question or a stuck prompt has no page, so it is a macOS notification that opens the task's session. No queue: "no need. they'd just be pile up in my browser. I can handle that."

**Merge buttons on the review page.** The owner: "If possible, a button on the page for executing the merge, or send message back to the worker for merge is good." The review page is served by the dispatcher on localhost (a per-page token in the URL, like grill-with-ui's server) and has three buttons: Merge, Send back (with a note box) and Hold. Merge records `approved:merge` on the issue, and the dispatcher merges with `--match-head-commit` at the page's head, with no model call; the task's primary thread is then told, to tidy its worktree. Send back sends the note to the primary thread (ADR 0019). Hold records it and does nothing else.

**Cost.** Visualize's draw subagent runs on Sonnet. The first real design session is measured with `loop pi-cost`.

**Rejected:** a separate spec review after the grill; a one-focus-at-a-time queue; merging through the worker's model turn (costs tokens; the dispatcher merge is pinned to the head the owner saw).
