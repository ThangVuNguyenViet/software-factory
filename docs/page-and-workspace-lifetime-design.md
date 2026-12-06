# Owner pages and workspaces outlive their worker (sf#691)

Design doc and spec for sf#691, from the design session of 7 Dec 2026. The logs of 5 and 6 Dec show three ways an open task lost its page, its workspace or the owner's answer. The dispatcher's tick gets three jobs to stop that: a **page keeper** that serves each waiting owner page again and reopens its tunnel, a **removal rule** that keeps a workspace until its task is closed (and a hook that refuses a hand removal of an open task's workspace), and a **resume** that starts a fresh worker for an open task whose worker or workspace is gone. A checked model (TLC) shows today's flow breaking all three rules and the proposed one holding them. The evidence is in `docs/research/2026-12-07-why-workspaces-and-pages-died.md`; the model in `models/workspace/` (moved from `docs/research/sf-691-model/` by sf#702). The visual is `docs/page-and-workspace-lifetime-visual.html`.

Owner's answers (7 Dec 2026, 17:15 UTC, grill page round 1): accepted the recommendation on all four questions (Q1 A, Q2 A, Q3 A, Q4 A). ADR 0030 records them. STATUS: spec approved by the owner (7 Dec 2026, 19:17 UTC, "Approve spec").

## Terms

- **owner page**: a page that waits on the owner: a grill page, a review page or a question page, listed on the waiting list (`<state>/waiting.json`). Avoid: card, UI.
- **page keeper**: the dispatcher's per-minute check that every owner page on the waiting list answers from the Mac, serving it again or reopening its tunnel when not. Avoid: watchdog, monitor.
- **workspace**: the Orca worktree a task's worker runs in, one folder per task and role. Avoid: worktree (in owner-facing text), sandbox.
- **hand sweep**: any removal of workspaces run by an agent or a person instead of the dispatcher's cleanup. Avoid: cleanup (that is wt-cap).

## Why

Owner (GOD chat, 7 Dec 2026) asked why recent workers and their workspaces died. Two workspaces were gone while their tasks were open and waiting on him (carehub#1135, sf#656), and several of his pages died when their worker ended.

## The answer table (the issue's request)

| Question | Evidence | Recommendation |
|---|---|---|
| Where does the page server run? | Mac grill pages die with the worker terminal (sf#629, braise-ai#6: page and session gone the same second, 6 Dec 06:34 UTC). VM grill pages keep running (9 of 11), but 8 are unreachable: the Mac's tunnel is opened once per page and never reopened. Review and question pages run from the tick and were fine. | Page keeper in the tick (Q1). |
| Removal rule | wt-cap removes on "branch PR merged": sf#656's design session workspace and Orca session went 2 minutes after its design doc PR #658 merged, task still open. Two hand sweeps on 6 Dec removed open tasks' workspaces by "idle, clean, pushed". | Remove only when the task is closed, nothing is unpushed, no waiting page points at it; only the dispatcher removes (Q2); a hook refuses hand removals of open tasks' workspaces (Q3). |
| Gone while open | carehub#1135: worker ended when an audit closed the issue by mistake (5 Dec 07:03), reopened 07:14, owner answered on the page 07:17, nobody has read it since. | Tick resumes a fresh worker from the pushed branch, which reads the unread answers first (Q4). |
| Who removed #1135 and #656 | #1135: the GOD finishing worker's hand sweep, `orca worktree rm --environment brother-vm` at 6 Dec 07:04:42Z, Orca trace `worktree.remove` at 07:04:55Z. #656: wt-cap at 14:31:11 ICT (07:31Z), log line "deleted ... software-factory-656-grill ... and its Orca session". | As above. |

Overlap with sf#665 (cleanup ticker and per-worktree setup): #665 keeps the disk floor and setup cost; who removes a workspace and when is decided here and #665 links to it.

## Locked decisions

**Q2: When may a workspace be removed?** Decision: **A, only when its task is closed, nothing is unpushed and no waiting page or question points at it; only the dispatcher removes it, through Orca** (owner accepted, 7 Dec 2026). ADR 0030.

| Option | User experience | Correctness | Risk | Cost |
|---|---|---|---|---|
| **A: task closed, nothing unpushed, no page waits; dispatcher only** | good | good | good | mixed |
| B: PR merged, plus a design-session exception | mixed | mixed | mixed | good |
| C: also after N idle days | mixed | mixed | mixed | good |

B lost because a task stopped or reopened for other reasons stays exposed (carehub#1135). C lost because nothing yet shows disk pressure from open tasks; with resume (Q4) it can come back if sf#665 finds it.

## Routine choices

- **Q1 Page keeper: A.** Every minute the tick probes each page on the waiting list from the Mac; a dead server is served again from its session folder on the same port, started by the dispatcher outside any worker terminal; a dropped tunnel is reopened. Workers still start their page as today.
- **Q3 Hand sweeps: A.** A hook refuses `orca worktree rm` / `git worktree remove` in agent sessions on an open dispatcher task's workspace, naming the task and the cleanup command; nothing else is blocked.
- **Q4 Lost worker: A.** The tick resumes an open task whose worker or workspace is gone: a fresh worker from the pushed branch, briefed from the state comments, drains the page's unread answers first; the page is served again; one line on the item. No owner question.

## Verified facts

See the answer table above and the research file; all four rows come from logs, Orca traces and transcripts, not from asking.

## Interfaces and seams

```python
# dispatcher/pagekeeper.py (new): one pass per fast tick, after the waiting list is written
def keep(state: Path, config, waiting: list[dict]) -> list[dict]:
    """For each grill/session page on the waiting list: probe its url from the Mac (HTTP GET, 3 s). When it does not answer:
    the page's machine is the task's machine; if its server is down there, serve the session folder again on the same port
    (grill-with-ui `serve --session S --port P --detach`, started by the dispatcher: on the Mac from the tick's own process
    tree, on brother-vm over ssh with setsid so no Orca terminal owns it); then reopen the Mac's tunnel (focus.tunnel, after
    clearing a stale control socket). Returns one record per action taken, for the tick log. Never opens a browser tab."""

# dispatcher/focus.py
def tunnel_alive(state: Path, task) -> bool          # ssh -S <sock> -O check <host>; a dead socket file is removed
def tunnel(state, task, url, host) -> bool           # unchanged, called again by the keeper when tunnel_alive is False

# libexec/wt-cap: the judge reads the task, not the branch
def judge(repo, path, branch, base, task_state) -> Optional[str]
#   task_state(branch) -> 'open' | 'closed' | None   from the branch name (<repo>-<n>-<role>) and the issue's state;
#   'open' -> refuse "task #<n> open"; a waiting page or ask whose session/worktree is this path -> refuse "page waits"

# hooks/claude/git-guardrail and hooks/pi/git-guardrail.ts: one more blocked command
#   `orca worktree rm ...` / `git worktree remove <path>` where <path> is a workspace of an open dispatcher task
#   -> exit 2: "workspace of open task <owner/repo#n>; the cleanup removes it when the task closes: libexec/wt-cap --repo <repo> --orca"

# bin/dispatch: resume an open task that lost its worker or workspace
def lost(task, rows) -> Optional[str]                # 'worker' | 'workspace' | None, from Orca's rows (gate.orca_rows) and the ledger
#   tick_task: when lost(task) and the task is not stopped for the owner by his own Hold: workers.start(... cold=True ...)
#   from the pushed branch with the resume brief (state comments, the grill session folder, "drain pending first");
#   say(task, 'resume-lost', why=...) and one line on the item
```

## Test plan

- `tests/test_pagekeeper.py`: a fake waiting list with three pages (up; server down; tunnel down) and fake probe/serve/ssh: the keeper serves the second again on the same port, reopens the third's tunnel, leaves the first alone; a page whose task closed is skipped.
- `tests/test_wt_cap.py`: a worktree whose branch PR merged but whose task is open is refused ("task #n open"); a closed task's clean, pushed worktree is deleted; a worktree a waiting page points at is refused.
- Hook tests (`hooks/claude/git-guardrail` test, `hooks/pi/git-guardrail.test.mjs`): `orca worktree rm --worktree path:<open task's workspace>` is refused with the task and the wt-cap command; the same on a closed task's workspace and an unrelated path runs.
- `tests/test_dispatch_resume.py`: an open task with no live worker (Orca row gone) gets one resume start with the cold brief; a task on the owner's Hold does not; a second tick does not start a second worker.
- Model: `models/workspace/Workspace.tla` (moved from `docs/research/sf-691-model/`, sf#701) with its configs, runs in `tests/run_all.py`, and each action's `handler:` line names the code above; the statechart `handlers` check runs on the PR head.

## Verification (per ticket)

- Page keeper: a **user-level verification run**, since it changes what the owner sees: kill one VM page's tunnel and one Mac page's server, run one tick, and load both pages from the Mac (HTTP 200 and the same session's questions).
- Removal rule and resume: a **formal model** (the checked statechart above), because it is a lifecycle with concurrency between the cleanup, hand sweeps and the tick, and a wrong step loses a session; the TLC paths become the replay tests above.

## Size and tickets

Medium: three independent changes in three files' worth of code each, one ticket each, built in parallel:

1. Page keeper (Q1).
2. Removal rule in wt-cap plus the hand-sweep hook (Q2, Q3).
3. Resume an open task that lost its worker or workspace (Q4).

## Out of scope

- Disk floor, pnpm store and per-worktree setup cost (sf#665).
- Teaching Orca itself to refuse removing a held workspace (Q3 option C).
- Who ran the 06:34 UTC Mac sweep on 6 Dec (not in any transcript).
- Closing tasks by audit: the mistaken close of carehub#1135 is a separate audit problem; resume (ticket 3) recovers from it.

## Risks

- A keeper that restarts a page on a port another process took: the probe sees the wrong page. The keeper checks the page's session id in its response before treating it as up.
- A resume loop on a task that keeps losing its worker: bounded by the existing rework cap.

## Deferred

None yet.

## Open threads

None yet.
