# Software-factory review loops: open-source options compared (HumanLayer, Arize, Plannotator and others)

Date: 2026-10-29 (Asia/Saigon). Follows `research-261029-1340-human-near-the-loop-review.md` and `research-261029-1350-owner-review-queue-and-manager-agent.md`. Question from the owner: before choosing where review comments go, compare the latest published, mostly open-source workflows for "a human reviews, an agent picks it up". Nothing was installed or changed; neither HumanLayer nor Plannotator is installed on this Mac (`~/.humanlayer`, `~/.plannotator` absent).

## Short answer

- **Two open-source tools already do the hand-off that the previous report proposed to write ourselves, and both support Pi.** (1) **Plannotator Inbox** (MIT or Apache-2.0, fully local): agents post plans, files and questions to one local inbox grouped by project; you annotate the Markdown/HTML and press Send; "your reply goes back to the session that asked" as its next turn. (2) **HumanLayer** (Apache-2.0 repo, cloud-synced): tasks group sessions and artifacts; you comment on artifacts; the `pi-humanlayer` extension gives the Pi agent tools to read and answer those comments.
- **Arize published a reference software factory (MIT) whose human gate is exactly yours:** reply `/ship` to merge or `/changes <what to fix>` to send it back, capped at 2 rework rounds. Every gate verdict is then stored as a label and used to grade the AI reviewers ("miss" vs "false alarm") and to test prompt changes before they go live. That matches your rule "turn each rejection into a rule or reviewer check". It needs GitHub PRs and Arize AX, so we copy the method, not the code.
- **The practitioners back your split.** Dex Horthy (HumanLayer CEO) shut down his lights-off factory and now argues "the judge is you": humans review product requirements, system architecture and program design *before* code, with HTML mockups and diagrams. HumanLayer's TDD step "needs separate approval of its system design and program design". OpenAI's factory routes review by risk and keeps human approval before production.
- **Recommendation: keep our ship pipeline (gate, AI review, `approval.md`) and trial Plannotator Inbox as your one review surface.** It replaces most of the [Ours] glue from the previous report (Orca card status, mission decision, master-as-router). It is local, so tenant screens never leave the Mac, and it is free. From Arize, take the `/ship` / `/changes` vocabulary, the rework cap and verdict-as-label. Treat HumanLayer as the closest match to the "Claude Projects" model, but it uploads transcripts, diffs and task files to HumanLayer Cloud (self-hosting guides are "in progress"), so trial it only on a repo without tenant data, if at all.
- **Dead ends:** LangChain Agent Inbox was archived on 20 Sep 2026. Vibe Kanban "is sunsetting". Gas Town's "Mayor" is the nearest open-source "manager agent across projects", but its runtimes are Claude Code, Copilot, Codex, Gemini and Cursor (no Pi), and it is a heavy tmux system.

## Comparison

| | Plannotator Inbox | HumanLayer | Arize software-factory | Mastra Factory | Gas Town | Ours today (ship + Orca + Pi missions) |
| --- | --- | --- | --- | --- | --- | --- |
| Licence | MIT or Apache-2.0 | Apache-2.0 (repo). The website FAQ still says "Not yet" open source; the repo is newer | MIT, 1 commit, demo | Open source; needs the Mastra platform for auth, DB, sandboxes | Open source | Ours |
| Runs where | Your Mac, `127.0.0.1`, files under `~/.plannotator/inbox/`. Phone via your Tailscale tailnet | Agents run on your Mac (daemon). Sessions, task files and diff sync to HumanLayer Cloud | Your Mac + GitHub + Arize AX SaaS | Mastra cloud dashboard, local or cloud execution | Your Mac, tmux | Your Mac |
| Uses your Claude subscription | Yes (it never runs a model for the hand-off) | Yes, "BYOK … no separate per-token bill" | Yes, Claude Agent SDK "reuses your local Claude Code auth"; the judges need OpenAI GPT-4.1 | Model provider of your choice | Claude Code by default | Yes |
| Pi support | `pi install npm:@plannotator/pi-extension`; Inbox tool off by default on Pi, switch on in Settings | `pi install git:github.com/humanlayer/humanlayer-pi`; mirrors the session; web messages reach pi; the web app cannot *start* a pi session | No (Python + Claude) | No | No | Native |
| What you review | Markdown, HTML, Mermaid, Graphviz, diffs, "guided review" of a change | Markdown/HTML/JSON artifacts, images, PDFs, diffs, inline comments | GitHub PR | GitHub PR, plans | PR via merge queue | `approval.md` with before/after PNGs and graphs |
| How your verdict reaches the agent | You press Send; it "arrives in the session that asked as a new turn once the session is idle" | Comment on the artifact or message the session; the agent calls `get_artifact_comments` / `reply_to_artifact_comment` | PR comment `/ship` or `/changes <notes>`; `--watch` resumes the parked run | Approve or edit at each stage on the board; "Signals" steer a running worker | Mail to the Mayor, who slings work to "polecats" | You type in the right session, or the master hands over by hand |
| Cross-project queue | Yes, threads grouped by repository | Yes, task board (Mine/Everyone) and notification bell "sessions waiting on you" | One repo | Per connected repo | Yes, "rigs" under one Mayor | Orca cards (unused: all 59 show `in-progress`) |
| Records approve/reject | Thread history in files; no approve state | Comment threads Open/Resolved; workflow checkpoints | Labels on the trace: `ship`, `changes`, `closed`, `automerged` | Stage moves | Beads ledger | Merge commit message only |
| Learns from your verdicts | No | "Compounding Engineering" (early access, closed) | Yes: reviewer miss / false-alarm, router overcautious / unsafe, promotion gate | Knowledge graph (coming) | No | No (proposed) |
| Cost | Free | Starter free (≤3 members, ≤200 sessions/month); Pro $100/user/month | Free code; Arize AX account | $0–$250/month platform | Free | Free |
| Maturity | Active; Inbox needs v0.28.9+ | Active, weekly releases (0.183.0 on 14 Oct 2026) | Demo for a blog post (22 Oct 2026) | Beta (8 Sep 2026) | Active | Working, manual hand-off |

## What each one teaches us

### Plannotator Inbox: the hand-off without a router

"The Inbox is one local window on your computer where agents leave you messages, questions, files, and guided reviews. You answer when you can. No agent waits on the Inbox … When you press Send, your reply goes back to the session that asked." Threads are grouped "by project: the repository, or the folder when there is no repository." Replies "never interrupt a running turn." Annotations on an attached file "go with your next send." It "listens on 127.0.0.1"; the tailnet option is "Tailnet only … The Inbox never uses Tailscale Funnel", and only your Tailscale login gets in. (plannotator.ai/inbox, docs.plannotator.ai/open-source/inbox)

Fit: our ship hard stop would post `approval.md` to the Inbox instead of only opening it in Orca's side pane. You annotate a screen pair ("note box should be full width") and press Send; the release session gets it as its next turn and runs ship step 5. Without a router there is no lookup from card to mission to child.

Not verified: what happens when the asking Pi session has ended or the terminal was closed (the docs only cover an idle session); whether images embedded in an attached `approval.md` render (Markdown and HTML do). Both need a 15-minute trial.

### HumanLayer: the "Claude Projects" shape, with Pi

"HumanLayer runs coding agents (Claude Code, Codex, OpenCode, Pi) on your machines and lets your team steer them from one place: tasks, sessions, plans, and reviews." A task is "a group of related sessions; a shared set of task files; one place for comments and review; a history that can continue across agents". "Reviewers can comment on synced documents in HumanLayer. Agents can read that feedback in later work." Release 0.181.0 (5 Oct 2026): "With the pi-humanlayer extension, read a pi session's transcript, task files, and diff in HumanLayer, reply or stop it from the web app, and have the agent answer artifact and diff comments." It also added "One bell lists sessions waiting on you." (github.com/humanlayer/humanlayer, docs.humanlayer.com)

Its workflow checkpoints are the published version of your "review only UI and system design": "A PRD needs approval of the full product solution. A TDD needs separate approval of its system design and program design … Normal implementation waits for manual review after its checks pass." (docs.humanlayer.com/explanation/workflow-phases)

Cost to us: the pi extension sends "your prompts, the model's replies and thinking, tool calls and results … everything in the task folder … the task diff" to HumanLayer Cloud, and "Self-hosting … Guides for running it yourself are in progress." For KFC and CAREHUB that puts tenant data and screenshots in a third party's cloud. Also, "the web app can't start a pi session", so a rejection made with no pi session open waits until one runs.

### Arize software factory: verdicts as data

Stations: spec → build → CI with a "babysit" fixer (max 3) → three reviewers (correctness, security, tests) → router → human gate → release. "The human review gate is the final call before merge: /ship to merge, or /changes with notes to send it back to babysit." `FACTORY_MAX_REWORKS` defaults to 2. "Agents never write to GitHub. They return structured JSON, and the orchestrator does the commits, pushes, comments, merges and releases." The router is an agent above "a rules floor (reviewer flags, low confidence, high spec risk, deleted tests, big diffs, sensitive files) [that] always wins." (github.com/jimbobbennett/software-factory)

The lesson is the loop after the gate: "the gate's verdict is a free label for the reviewers." Each reviewer gets **agree**, **miss** ("approved, but the gate asked for changes") or **false alarm** ("asked for changes, but the gate shipped it"); the router gets correct / overcautious / unsafe. A prompt change is promoted only when "misses go down and false alarms don't go up." The first fix ("look harder") made no difference; the second added rules learned from the misses and removed them in 3 of 3 runs, though the author notes this is "an in-sample result." He also found the human gate wrong twice in one batch: "I'd audit a sample of gate verdicts regularly rather than trusting them blindly." (arize.com blog, Jim Bennett, 22 Oct 2026)

Fit: our ship reviewers already write `review.md`; your approve/reject on `approval.md` is the gate verdict. Storing each verdict next to the review findings would show which reviewer missed what you caught. It needs no Arize account: a JSONL row per verdict is enough to start. [Ours] for that storage choice; the method is Arize's.

### Others, briefly

- **Mastra Factory** (beta, 8 Sep 2026): configurable board "Intake → Triage → Planning → Build → Review → Done … run each step on manual or auto mode"; full-auto "was bursty … generating a lot of difficult-to-review work", so they went back to per-stage manual. Writes 25–35% of Mastra's PRs. PR- and platform-centred.
- **Gas Town**: "The Mayor … a Claude Code instance with full context about your workspace, projects, and agents. Start here." Projects are "rigs"; workers are "polecats" with "persistent identity but ephemeral sessions"; a Bors-style merge queue. Closest to "one manager across projects", but no Pi runtime.
- **OpenAI** (Pragmatic Engineer, 15 Sep 2026): risk-classified review ("high-risk changes invoke more reviews or mandate a human reviewer"; low-risk areas can opt in to auto-approval); after "a human approves a change for production", an agent handholds the rollout. Self-reported throughput, no published quality figures.
- **Dex Horthy, "Why Software Factories Fail"** (Jul 2026): "For now, the judge is you"; front-load product review, system architecture, program design and vertical slices; "I don't describe it -- I mock it up." PostHog's reply (11 Aug 2026) agrees review is the bottleneck and adds that agents need production signals to design well.
- **LangChain Agent Inbox**: archived 20 Sep 2026. **Vibe Kanban**: "is sunsetting." **Conductor**: Mac app for parallel agents, review path ends in a GitHub PR.

## What changes against the previous recommendation

| Previous report proposed | With these findings |
| --- | --- |
| Ship hard stop sets an Orca card + opens a Pi mission decision [Ours] | Ship hard stop posts `approval.md` to Plannotator Inbox (existing tool). The Orca card stays optional |
| Master Pi session routes your words to the right worker [Ours] | Not needed for live sessions: the reply goes to the session that asked. A router is needed only when that session has ended (to be tested) |
| Approve/reject in plain words | Use Arize's `/ship` and `/changes <notes>`; cap rework at 2 rounds, then escalate to you |
| "Turn each rejection into a rule or reviewer check" | Arize's miss / false-alarm labels and promotion gate are the published method |

## What I searched for and did not find

- No tool that binds an approval to a commit SHA for non-PR artefacts (screens, graphs). Arize uses the PR; Plannotator and HumanLayer keep comment history but no approve state.
- No HumanLayer self-hosting guide; no statement that the pi extension can skip uploading transcripts while still syncing comments.
- No Pi runtime for Gas Town, Mastra Factory or Symphony.
- Not verified: Plannotator's behaviour when the asking session is gone; image rendering inside an attached Markdown file; the HumanLayer pricing page's session limit applying to pi-mirrored sessions.

## Unresolved questions

1. Trial Plannotator Inbox on the next ship (install it and its Pi extension on this Mac)? This is the owner's call because it installs software.
2. Keep the HumanLayer option open for non-tenant repos, or drop it because of cloud sync?

## Sources

1. HumanLayer repo README — https://github.com/humanlayer/humanlayer ; pi-humanlayer README — https://github.com/humanlayer/humanlayer/tree/main/apps/riptide-pi-extension ; docs home (12 Oct 2026) — https://docs.humanlayer.com ; How workflow phases fit together (3 Aug 2026) — https://docs.humanlayer.com/explanation/workflow-phases ; How tasks work (2 Aug 2026) — https://docs.humanlayer.com/explanation/tasks ; Run a workflow — https://docs.humanlayer.com/guide/skills-workflows ; Release notes (to 0.183.0, 14 Oct 2026) — https://docs.humanlayer.com/release-notes ; website and pricing — https://www.humanlayer.dev/
2. Arize, How to build a software factory that tests its own prompts, Jim Bennett, 22 Oct 2026 — https://arize.com/blog/how-to-build-a-software-factory-that-tests-its-own-prompts/ ; repo — https://github.com/jimbobbennett/software-factory ; Own the loop, Aparna Dhinakaran, 6 Jul 2026 — https://arize.com/blog/own-the-loop-field-guide-agent-harnesses/ ; Closing the Loop, Mikyo King, 17 Feb 2026 — https://arize.com/blog/closing-the-loop-coding-agents-telemetry-and-the-path-to-self-improving-software/
3. Plannotator repo — https://github.com/backnotprop/plannotator ; Inbox page — https://plannotator.ai/inbox/ ; Inbox docs — https://docs.plannotator.ai/open-source/inbox ; LICENSE-MIT — https://github.com/backnotprop/plannotator/blob/main/LICENSE-MIT
4. Dex Horthy, Why Software Factories Fail, part 1 (24 Jul 2026) — https://x.com/dexhorthy/article/2080697380379427275 ; part 2 (25 Jul 2026) — https://x.com/dexhorthy/article/2081058573556306030
5. Mastra Factory — https://mastra.ai/factory ; Announcing Mastra Factory Beta, 8 Sep 2026 — https://mastra.ai/blog/announcing-mastra-factory-beta
6. Factory 2.0, 15 Jun 2026 — https://factory.com/news/software-factory
7. Gas Town — https://github.com/gastownhall/gastown
8. Inside OpenAI's agentic software factory, Pragmatic Engineer, 15 Sep 2026 — https://newsletter.pragmaticengineer.com/p/openai-software-factory ; evaluation of its free sections — https://github.com/FlorianBruniaux/claude-code-ultimate-guide/blob/main/docs/resource-evaluations/2026-09-15-openai-agentic-software-factory.md
9. PostHog, Can software factories actually work?, 11 Aug 2026 — https://newsletter.posthog.com/p/software-factories
10. LangChain Agent Inbox (archived 20 Sep 2026) — https://github.com/langchain-ai/agent-inbox ; Vibe Kanban — https://github.com/BloopAI/vibe-kanban ; Conductor docs — https://www.conductor.build/docs
