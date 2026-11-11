# Software Factory: The Owner Near The Loop

## Destination

One solo owner runs several projects through agents on one Mac, with no GitHub PRs. The owner talks to each project's session to brainstorm and plan, and reviews only design (API contracts, ViewModel state, how values flow) and UI diffs before anything reaches `main`. Review requests reach the owner in one place (Agent Orchestrator's sessions and their review pages); the verdict is a chat reply in the session that asked, or the Ship button: `ship` or `changes: <notes>`. Later, a monitor watches each live system, proposes a fix and asks for review the same way.

## Notes

- Research: [human near the loop](../../research/research-261029-1340-human-near-the-loop-review.md), [review queue and manager agent](../../research/research-261029-1350-owner-review-queue-and-manager-agent.md), [open-source tools compared](../../research/research-261029-1405-software-factory-review-tools-comparison.md), [central vs per-project, by phase](../../research/synthesis-261029-1423-central-vs-per-project-agents.md).
- The routine itself: [scripts/ship/README.md](https://github.com/ThangVuNguyenViet/hackathon/blob/main/scripts/ship/README.md).

## Decisions so far

- **Conversation stays per project; attention and verdicts go to one list (owner, 2026-10-29).** A central agent does not relay brainstorming.
- **Orca's Agent Dashboard is the review board (owner, 2026-10-29; superseded 2026-11-11, below).** Settings → Experimental → Agent Dashboard, filtered to Workspace status `in-review`; the waiting release agent shows as a card whose preview is its one-line request. Worktree cards set to `in-review` and unread; `approval.md` in Orca's side pane. Not adopted now: Plannotator Inbox (revisit if typed comments prove too vague), HumanLayer (uploads transcripts and diffs to its cloud), Gas Town and Mastra Factory (no Pi, PR-centred).
- **Verdict words and rework cap from Arize's reference factory (owner, 2026-10-29), typed without a slash so Pi and Claude Code do not take them as commands:** `ship` or `changes: <notes>`; at most 2 rework rounds, then the agent stops and asks.
- **A button on the page (2026-11-05):** [ticket 465](issues/465-the-owner-answers-with-a-button-on-the-page.md): the Ship button merges through a local server with no model turn; a reply still works.
- **One visual page (2026-11-05):** [ticket 464](issues/464-the-owner-reviews-one-visual-page-before-a-merge.md): the page is built by a script and the steps run as an AIP procedure, replacing the Pi and Orca steps below.
- **Shipped (2026-10-29):** ticket 361, merged as eb7fb3021; the deterministic steps became a script; ticket 374 moved it to ~/.pi/agent/scripts/ship for every project and ship reports left git.
- **No router:** the release session stays open at the hard stop, so the reply returns to it.

- **The ticket loop is code (2026-11-05):** [ticket 466](issues/466-the-ticket-loop-is-a-procedure-not-a-prose-rule.md): `loop/loop.yaml` (scripts, no model; moved from hackathon's `.claude/skills/ticket-loop` on 2026-11-12) proposes unblocked tickets on every merge, CI and ticket event, and proposes features when none is queued; the owner reads one needs-review list.
- **AO is the board; Orca/Claude Projects retired (owner, 2026-11-11).** Agent Orchestrator owns the sessions, their worktrees, the AI review and the merge. The loop starts a ticket only on the owner's `start <n>`, as `ao spawn --project <p> --issue <n>`, and never twice (`ao session ls --json`). `bin/ship` keeps the gate, the diff, the approval page and the owner's verdict; its review is `ao review trigger` / `ao review ls`, and its merge `ao pr merge <n> --url --expected-head-sha <approved commit>`. The Superagent hub (`manage.py`, `projects.json`, `bin/superagent-supervise`, `bin/setup-superagent-project`) and the Claude Code session hooks (`bin/session-track`, `bin/session-clean`) are gone: AO's session lifecycle, `ao.session` Docker labels and preRemove replace them.

## Tickets

| # | Ticket | Blocked by |
|---|---|---|
| 361 | [The owner's verdict goes back to the session that asked](issues/361-the-owners-verdict-goes-back-to-the-session-that-asked.md) | |
| 362 | [A monitor proposes a fix through the same review](issues/362-a-monitor-proposes-a-fix-through-the-same-review.md) | 361 |
| 374 | [Every project ships through one kit](issues/374-every-project-ships-through-one-kit.md) | 361 |
| 385 | [Graphs in reports stay Mermaid](issues/385-graphs-in-reports-stay-mermaid.md) | |
| 464 | [The Owner Reviews One Visual Page Before A Merge](issues/464-the-owner-reviews-one-visual-page-before-a-merge.md) |  |
| 465 | [The Owner Answers With A Button On The Page](issues/465-the-owner-answers-with-a-button-on-the-page.md) |  |
| 466 | [The ticket loop is a procedure, not a prose rule](issues/466-the-ticket-loop-is-a-procedure-not-a-prose-rule.md) | |
| 469 | [The Ticket Loop Runs Once At A Time And Logs Each Run](issues/469-the-ticket-loop-runs-once-at-a-time-and-logs-each-run.md) | 466 |
| 470 | [A Started Ticket Is Done When A Script Says So](issues/470-a-started-ticket-is-done-when-a-script-says-so.md) | 469 |
| 471 | [Every Ship Review Page Is Built By The Script](issues/471-every-ship-review-page-is-built-by-the-script.md) | |
| 472 | [The Ticket Loop Is Drawn As A Statechart From Its YAML](issues/472-the-ticket-loop-is-drawn-as-a-statechart-from-its-yaml.md) | |
| 473 | [The loop and the ticket check read this repo](issues/473-the-loop-and-the-ticket-check-read-this-repo.md) | |
| 474 | [The loop runs on a bare Mac and counts only its own worktrees](issues/474-the-loop-runs-on-a-bare-mac-and-counts-only-its-own-worktrees.md) | |

## Fog

- Whether the design review (API, ViewModel, data flow) should also happen at the plan stage, before code, as HumanLayer and Dex Horthy do. Raised with the owner on 2026-10-29, not decided.
- Each verdict could be logged beside the review findings to grade the AI reviewers (Arize's miss / false-alarm labels). Not started.
