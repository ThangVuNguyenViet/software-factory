---
status: accepted
date: 2026-12-05
decided-by: owner (5 Dec 2026, reversing the same morning's "no automatic retro")
---

# A retro on every task with friction and one in five of the rest

The owner takes Matt Pocock's chief-of-staff rule: after friction, fix the cause, not the workaround. So when a PR merges, the dispatcher starts a retro (`start_retro`, `dispatcher/retro.py` `decide`) for:

- every task with friction: a Send back, a failed verify, more than one rework, or the `friction` label (a critic Must-Fix alone is the critic working and starts none; it is named beside the others: owner, 7 Dec 2026, when 15 of 22 retros came from it alone);
- about one in five of the rest (`dispatcher.yaml` `retro.sample: 5`, a hash of the task id, so a repeated tick gives the same answer).

A retro task never gets a retro: an issue a retro files carries `From: retro:<task>` in its body, or the `retro` label.

The retro is one short Sonnet session on the Mac, where GOD's wiki is. It reads the issue, the PR, and the task's design and implementor session files (ADR 0024; a file on another machine is read over ssh). It opens no PR and starts no helpers. Its results go to two places:

1. **GOD's wiki.** Each lesson is one dated claim on its topic page with the commit or PR it rests on, through `libexec/god-wiki add` (which refreshes the index).
2. **The cause of any friction.** It is filed with `bin/dispatch file-change`, which makes a step:grill issue. The retro never fixes it itself.

**Replaces:** the morning of 5 Dec 2026's "a retro runs only when he asks for one", and #561's retro that opened a PR against software-factory.

## Look wider (owner, 6 Dec 2026)

Every retro with friction also searches the code and the briefs for the same pattern elsewhere ("whenever we find an issue, look wider") and files what it finds as one issue, with each place named.

## Amended 8 Dec 2026: signals are facts, never text or file overlap (sf#809, from #872 and #871)

Owner, 8 Dec 2026, design page round 3 (accepted every recommendation). "Fixed it later" is a fix PR that names the task or its merge
commit and merged after it; shared files no longer count. "Critic Must-Fix" comes from the critic's findings record with at least one
item. "Sent back" is read the way the rework counter reads it (a merge conflict or a moved head never counts). CI failed is a completed
run that ended failure or timed out; a cancelled run says nothing. Rejected: a hub-file list (one more list to keep current), reading
comment counts, an ignored-jobs list.
