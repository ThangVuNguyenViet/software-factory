# 0044: A stop of a worker no task owns is asked once, then GOD's; a Waiting note counts from Orca's progress note

Date: 8 Dec 2026. Decided by: the owner, on the sf#877 grill page (Q1, Q2 and Q4 accepted).

## Question

Orca's stop report ("Worker stopped without reporting") for a worker GOD started itself filed a factory fix issue at once (sf#877), because sf#656's ask-once ran only for workers a dispatcher task owns. And on the Mac a worker's Waiting note is kept by Orca as a progress note, never mailed, so no Mac worker's note ever reached the dispatcher.

## Decision

- A stop report of a worker no task owns is asked once, like any worker; a second silent stop goes to GOD's chat (the router line is `handled: false`), never to a fix issue.
- Every worker GOD starts gets the Waiting note and worker_done lines in its brief, appended by GOD's `orca` tool in code.
- On a stop report the dispatcher also reads the worker's progress note in Orca (`worker-show --json`: `progress`, `progressUpdatedAt`); a "Waiting:" note written in the last 6 hours makes the stop no news.

## Rejected

- Every stop of GOD's worker straight to GOD's chat: a GOD turn per forgotten note.
- Asking once, then filing as today: a design session about the factory for ad hoc work.
- Dropping them: a stuck worker goes unseen.
- A rule in GOD's instructions instead of code: a rule the model must remember is what failed.
- A different mail type for the Waiting note in every brief: changes every brief and relies on Orca's delivery rules again.
