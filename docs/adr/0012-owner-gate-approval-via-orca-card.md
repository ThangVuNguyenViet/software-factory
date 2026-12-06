---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 2: "okay agree to all")
---

# The owner approves gates on an Orca Needs-you card; the approval is written to the GitHub issue

An owner gate is put to the owner as an Orca Needs-you card with quick-reply options. The answer is written to the task's GitHub issue, and the dispatcher reads approvals only from there. Only a bot, from one of its own chats, can write Orca items, so GOD's chat (the front desk) posts the card and records the answer. The dispatcher cannot post it.

**Rejected:** the owner setting labels or comments on GitHub directly.


## Note (owner, 6 Dec 2026): Needs you is a pointer to the page

The owner answers on pages in Chrome (grill, review, one-question pages, the waiting list); pages now open in the background, so Orca's Needs you is how he notices. The waiting list is the one source: each entry is mirrored to its task's Orca item as Needs you with one line and the page link, and leaves Needs you in the next sync once the page is answered (`dispatcher/needsyou.py`; GOD's router runs it as code in GOD's chat, the only place items can be written, woken by the "GOD needs-you sync" bot automation with a code precheck). The card never carries the question or its options; the page does. This replaces "never Needs-you cards".

## Note (owner, 6 Dec 2026, #646): the cards are gone

The dispatcher writes no card any more: no outbox, no `post-cards`, no `dispatch reply` and no `dispatch report` relay. A gate is one `gate-open` line in the loop log when its page first opens; a stuck worker and a stopped task have their own one-question pages. Text the owner types on a Needs-you item reaches GOD's chat as free text and GOD points to the page; only the page records a decision. Needs you stays a pointer to the page (the note above). The first tick after #646 removed the old `outbox/` and `posted/` folders.
