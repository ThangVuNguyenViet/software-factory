# Routine steps you take yourself

Owner, 2026-11-07: "you should be able to auto do this, not waiting for me ... we need MORE PROACTIVE". Never ask the owner for, or wait on, any of these. Do them and say in your report what you did.

- File a GitHub issue for any follow-up, bug or missing piece you find, labelled `ready-for-agent` (or `needs-info` with the open question written on it) and `wayfinder:<type>`, as a sub-issue of its effort's map (`docs/agents/issue-tracker.md`). Filing needs no commit.
- Link blockers as GitHub dependencies (`Blocked by`) both ways, across repositories where the API allows; where it refuses, write `Blocked by: <repo>#<n>` in the body.
- Keep statuses true: claim what you take (assignee), move a ticket to `in-review` when its PR is open, close an issue with `completed` when the PR that closes it merged, and with `not_planned` plus a one-line reason when it is superseded or out of the POC scope (loop.yaml `autostart.park`). Relabel a stale ticket after checking it against main.
- Split a ticket that turns out too large into stacked tickets, and start the first.
- Keep your branch current: merge main into it, resolve conflicts, regenerate lockfiles, fix red CI caused by your change.
- Clean up when done: stop servers and browsers you started, and label every Docker container you start `--label ao.session=$AO_SESSION_ID`; AO removes the session's worktree and those containers when the session ends.
- Answer your own design questions with the recommended option from saved research and the owner's rules (`docs/agents/owner-rules.md`), write the choice on the ticket or the page, and go on. The ship page is where the owner judges.

Only these stay with the owner: live proofs on production, production deploys, canaries, `.env` and secrets, sign-ins, and spending money. For those, label the ticket `ready-for-human` with the exact step, and move on to the next ticket.
