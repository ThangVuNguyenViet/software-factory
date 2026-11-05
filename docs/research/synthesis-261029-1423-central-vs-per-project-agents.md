# Where the owner talks to agents: one central place or per-project sessions, by phase

Date: 2026-10-29 (Asia/Saigon). Builds on the three research reports of today (`research-261029-1340-…`, `research-261029-1350-…`, `research-261029-1405-software-factory-review-tools-comparison.md`). No new sources; this is the synthesis the owner asked for. Anything without a cited product is marked [Ours].

## Short answer

Split by how much information each exchange carries.

- **Conversation (brainstorming, planning) stays in the project session.** It is high-bandwidth: many turns, each depending on code the session has read. A central proxy would relay every turn and lose detail at each hop. No product we found does this: Claude Projects' coordinator "sees what threads report back, not every step they take"; HumanLayer, Devin, Codex and Mastra all put you in the work item's own session.
- **Attention and verdicts (review, approve/reject, alerts) go to one central list.** They are low-bandwidth and structured: "this needs you", then "ship" or "changes: …". Every product centralises these: Orca's activity view, HumanLayer's bell ("sessions waiting on you"), Plannotator's Inbox, Mastra's board, Symphony's tracker.
- **No AI router is needed, because each review item carries its return address.** Plannotator sends "your reply … back to the session that asked". Arize parks the run under its issue number and `--watch` resumes it. Symphony keys everything by issue. The "decision API" is a reply-to field, not a model choosing a session.

So the hybrid is **one central inbox, local conversations**. The abstraction cost is paid only where it is cheap: the inbox shows a summary and a link, and the moment you need depth you are taken into the session that owns the work.

## Abstraction cost, per phase

| | Visit each project session (today) | One central agent or place |
| --- | --- | --- |
| **Phase 1: brainstorm and plan** | Full context, no relay, fastest back-and-forth. Cost: you must find the right session (the activity view now solves most of this) and carry cross-project ideas yourself. | Every turn crosses two agents: slower, double tokens, and the proxy paraphrases. It does not know the code, so it either asks the project agent each time or guesses. **Not worth it.** |
| **Phase 2: review** | You open each project's `approval.md` and type your verdict in that session. Cost: hunting (20 terminals in one release worktree today), and reviews get missed. | One list of "needs review" items across projects, each opening its Markdown. Verdict goes back by reply-to. Cost: setting up the inbox once, plus each ship run posting to it. **Worth it.** |
| **Phase 3: monitor** | Nobody watches until you ask. | One watcher per live system posting alerts into the same inbox. **Worth it**, as long as the watching itself is not an agent (below). |

The cost of a central place grows with how often information must cross it and how much detail each crossing carries. Brainstorming crosses often with full detail; review and alerts cross rarely with a summary. [Ours] framing; the product evidence above supports it.

## Phase 1: brainstorming and planning

- Keep talking to the project session. In this repo, the two tenant sessions (CAREHUB chatbot, KFC) are the right split. The shared recommendation module is a third, independent lane: when both tenants need a module change, open one session on the module itself instead of having each tenant session edit it.
- A central agent helps only for questions that span repos, for example "what do braise and paino share?". It answers by reading the repos, not by relaying a chat.
- The useful published addition is **when** to review. Dex Horthy (HumanLayer) and HumanLayer's workflow put the design review before the code: "A TDD needs separate approval of its system design and program design." That is exactly what you want to review (API design, ViewModel state, how variables connect). Approving it at the plan stage, while it is still a short document, is cheaper than discovering it in a finished branch. At ship time you then check only that the built design matches the approved one, plus the UI diff.

## Phase 2: review, human near the loop, all local

The flow, using only pieces that exist:

1. **Plan approved in the project session** (your words in chat, as today).
2. **The worker builds in its own worktree**; nothing touches `main`.
3. **Ship stage** (gate, AI review) writes `approval.md`: a one-line summary, the as-built design (API contracts, ViewModel state, data flow graph rendered to PNG) diffed against the approved plan, and the before/after UI pairs. No code.
4. **The item lands in your central list** with its return address (repo, worktree, session). Today's candidates: Orca's activity view plus card status, or Plannotator Inbox (local, Pi extension, not installed yet).
5. **You reply `/ship` or `/changes <notes>`** (Arize's vocabulary), annotating the screen or graph you mean.
6. **The reply goes to the session that asked.** `/changes`: it reworks and posts a new item (at most 2 rounds, then it stops and asks you). `/ship`: it merges locally into `main`. The merge commit names the approved commit, and the merge refuses if the branch moved after your approval [Ours: the previous report found no tool that binds approval to a SHA for non-PR artefacts].

Your green light is a chat message, not a Git command or a GitHub button. There is no PR.

One limit to test before relying on it: if the session that asked has ended, the reply has nowhere to go. The fallback is the one already designed: start a Pi agent in that worktree with your verdict as its brief (`orca agent launch --agent pi`).

## Phase 3: monitoring

The pattern in every factory we read is **code watches, an agent explains**: OpenAI's Perf Factory and Sevbot act on alerts, and Sevbot "determines possible mitigations but never executes any". Two ways to get the alert:

| | Event (push) | Polling (pull) |
| --- | --- | --- |
| How | A CloudWatch alarm fires, then SNS, then something that reaches your Mac | A script on your Mac asks AWS "any alarm in ALARM state?" every N minutes |
| Token cost | Zero until it fires | Zero if the check is a script, not an agent |
| Catch | Your Mac has no public address, so SNS cannot call it directly; it needs email, Slack or a relay | Delay up to N minutes; the Mac must be awake |

Recommendation: polling by script, waking an agent only on trouble. Orca automations already support this: `--precheck <command>` runs before each scheduled run, and "exit code 0 continues, anything else records a skipped run". The check (for example `aws cloudwatch describe-alarms --state-value ALARM` with the `kfc` profile) costs no tokens. Only when it finds an alarm does the agent start: it reads logs and metrics, writes a short diagnosis, and posts it to the same central inbox. It never deploys or changes anything without your `/ship`. Read-only, so it respects "the Studio serves, jobs compute". CloudWatch alarms are AWS's own event source, so the "event" part already exists; we only poll its state.

## Phase 3 extended: the monitor proposes the fix (owner, 2026-10-29)

The monitor does not stop at a diagnosis. On an alarm it: (1) collects evidence (logs, metrics, traces, the deploy or commit that preceded it); (2) writes the root cause and the wrong shape behind it (AGENTS.md "Fix the shape, not the symptom"); (3) opens a ticket with that evidence (no build without a ticket); (4) starts a worker in its own worktree that builds the fix; (5) runs the same ship stage as phase 2: gate, AI review, `approval.md` with the system diff, graphs, artifacts and UI diff when a screen changed; (6) posts it to the same central list. Your `/ship` or `/changes` works the same way. One open fix per incident: a repeat alarm adds to the open item instead of starting a second worker [Ours].

Published precedent: OpenAI's Perf Factory agents "identify real latency regressions, root-cause them and propose fixes, which re-enter the pipeline at the Codex stage"; its Sevbot "determines possible mitigations but never executes any". Factory 2.0: "Monitoring that deployed software generates more signals. The entire system is a continuous feedback loop."

Limit: a mitigation that cannot wait for a merge (roll back, scale up) is still yours to order; the monitor proposes it in the item and does nothing until you reply.

## How many phases in the agentic SDLC

There is no standard count; published factories use 6 to 9. Mapped onto one loop:

| # | Phase | OpenAI (9) | Factory 2.0 | Mastra (6) | Arize (7) | HumanLayer QRSPI |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Signal / intake | human defines outcome | signals | Intake | issue | |
| 2 | Triage and spec | context gathering | triage | Triage | Spec | Questions, Research |
| 3 | Design and plan | | planned changes | Planning | | Design, Structure, Plan |
| 4 | Build and verify | implement; build, test, CI | build, test | Build | Build, CI + babysit | Implement |
| 5 | Review and gate | agentic review, human approval | review, secure | Review | 3 reviewers, router, human gate | |
| 6 | Release | agentic deploy | ship | Done | Release | |
| 7 | Observe and respond | observe; Perf Factory; Sevbot | monitor → signals | | | |

Your three phases cover the loop: phase 1 is steps 1–3, phase 2 is steps 4–6, phase 3 is step 7, which feeds step 1 again. Human checkpoints in the published factories sit at steps 3 (design approval) and 5 (merge gate), plus any production action in step 7.

## What this asks of you

1. Adopt the split: conversation stays per project, attention and verdicts go to one list.
2. Choose the list: the Orca activity view and cards (nothing to install), or Plannotator Inbox (install, local, free).
3. Move the design review (API, ViewModel, data flow) to the plan stage, keeping only the as-built check and UI diff at ship.

## Unresolved questions

- Does the reply reach a session that has ended (Plannotator, untested)?
- Which live signals count as "unwell" per system (KFC serving, CAREHUB bot)? This needs one alarm list per tenant before the watcher is useful.
