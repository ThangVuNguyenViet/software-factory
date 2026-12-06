---
status: accepted
date: 2026-12-06
decided-by: owner (6 Dec 2026, sf#629 grill round 1, accepted the recommendations)
---

# Unanswered grill questions are recorded as unconfirmed defaults, never block the approval; the dispatcher-task critic is named exactly

On carehub#1155 three grill questions were never answered. The task was approved through the parent's "start them all", and the build went ahead on the recommendations with nothing said. The approval is not refused for open questions, because that would hold up bulk approvals. Instead, `bin/dispatch approve <task> grill` reads the grill session and records every open, reopened or deferred question with its recommendation as **Built on default, unconfirmed**. The list goes on the issue and into the PR description's section of the same name, and its count goes on the merge card. Rejected: block approve until each question is answered or deferred (pick it if every decision must be explicit before a line is built), and leaving it to the implementor brief (a model has to remember, and the session may be on another machine).

The same task fixed the critic instruction. On a dispatcher task, `critic-decide` names the pi-subagents `reviewer` (Opus, pinned) with the exact call, never "child worker", and one shared sentence feeds it and the verify brief (ADR 0024 unchanged). Rejected: printing an Orca worker-start command per critic (an extra worktree and session, against ADR 0024). A lint on the wording waits for a repeat (owner, 6 Dec: code only when a mistake repeats). Design doc: `docs/critic-child-and-unconfirmed-defaults-design.md`.
