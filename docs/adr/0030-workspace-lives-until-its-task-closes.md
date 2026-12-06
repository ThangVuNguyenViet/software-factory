---
status: accepted
date: 2026-12-07
decided-by: owner (7 Dec 2026, sf#691 design session: accepted the recommendations on all four questions)
---

# A workspace lives until its task closes; owner pages outlive their worker

On 5 and 6 Dec open tasks lost their workspace, their page or the owner's answer: the cleanup (wt-cap) removed sf#656's design-session workspace 2 minutes after its design doc PR merged, because it judged by the branch's PR; hand sweeps by agents removed carehub#1135's, sf#629's and braise-ai#6's workspaces by "idle, clean, pushed"; Mac grill pages died with their worker's terminal and VM grill pages became unreachable when the Mac's tunnel dropped and was never reopened. Evidence: `docs/research/2026-12-07-why-workspaces-and-pages-died.md`.

**Decision.**

- A workspace is removed only when its task is closed (merged or cancelled; a design session's when its tracker closes), nothing in it is unpushed, and no waiting page or question points at it. Only the dispatcher's cleanup removes it, through Orca.
- A hook refuses `orca worktree rm` and `git worktree remove` in agent sessions on an open dispatcher task's workspace, naming the task and the cleanup command.
- The tick's page keeper probes every owner page on the waiting list each minute, serves a dead one again from its session folder on the same port (started by the dispatcher, outside any worker terminal) and reopens a dropped tunnel.
- An open task whose worker or workspace is gone is resumed by the tick: a fresh worker from the pushed branch, briefed from the state comments, reads the page's unread answers first; one line on the item.

**Rejected.** Keeping "branch PR merged" with a design-session exception (leaves stopped tasks exposed); removing open tasks' workspaces after N idle days (possible later now that resume exists, if disk demands it); guidance only against hand sweeps (the mistake repeated); teaching Orca to refuse (outside this repo); asking the owner Resume or Close (a lost worker is never his, per his rules).

Checked model: `models/workspace/Workspace.tla` (moved from docs/research/sf-691-model; `today.cfg` shows today breaks all three rules, proposed holds them). Disk floor and setup cost stay with sf#665.
