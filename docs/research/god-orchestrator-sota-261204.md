# GOD orchestrator: how others run many agents across projects (4 Dec 2026)

The question: GOD (the Orca bot) keeps failing. Who runs agents at scale, and how do they keep work moving and humans in the loop only where it matters? The diagnosis of GOD's failures is in `~/.pi/agent/memory/daily/2026-12-04.md` ([[god-diagnosis]]). Raw page captures are in `~/tmp/god-diagnosis/src/`.

## Who does it, and at what volume

| System | Volume claimed | Source |
|---|---|---|
| pstack (Lauren Tan / poteto, Grok Bot at SpaceXAI) | ~2,000 PRs a month for her; "hundreds of PRs a day" into Grok Bot from the whole team; ~2,500 in Aug 2026 | [poteto, "Complete Guide to pstack Pt. 1"](https://x.com/poteto/article/2094457600259842065), [tenten write-up](https://developer.tenten.co/pstack-verification-agent-merge) |
| Stripe minions | 1,300+ merged PRs a week, no human-written code, all human-reviewed | [Stripe Part 1](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents), [Part 2](https://stripe.dev/blog/minions-stripes-one-shot-end-to-end-coding-agents-part-2) |
| Ramp Inspect | ~75% of Ramp's merged PRs | [Ramp builders](https://builders.ramp.com/post/why-we-built-our-background-agent), [Linear case study](https://linear.app/customers/ramp) |
| OpenAI Symphony | open spec + Elixir reference; tracker-driven daemon | [SPEC.md](https://github.com/openai/symphony/blob/main/SPEC.md) |
| Gas Town (Steve Yegge) | dozens of parallel Claude Code agents, multi-project | [README](https://github.com/steveyegge/gastown) |
| Red Queen | deterministic, zero-token orchestrator with human gates | [README](https://github.com/odyth/red-queen) |

So "100 PRs a day" is real, but it's a team's number. Every one of these systems is built differently from GOD in the same few ways.

## Seven patterns they share

1. **Deterministic code owns the pipeline; the LLM runs inside boxed nodes.** Stripe "blueprints" are "a state machine that intermixes deterministic code nodes and free-flowing agent nodes"; "putting LLMs into contained boxes compounds into system-wide reliability" (Stripe Part 2). Red Queen is "a deterministic state machine … zero tokens" with spec → human gate → code → review → test → human review (Red Queen README). Symphony's orchestrator is plain code that "owns the poll tick" and "decides which issues to dispatch, retry, stop, or release" (SPEC §3). **GOD does the opposite:** an LLM router with no shell is the scheduler, and its rules live in prose (SOUL.md), with the owner ruling on 3 Dec that scripts enforce nothing.

2. **One authoritative state, recoverable from a durable record.** Symphony: "Maintain a single authoritative orchestrator state for dispatch, retries, and reconciliation", with restart recovery from the tracker and filesystem (SPEC §2). Gas Town keeps work state in the git-backed Beads ledger and hooks, so work "survives crashes and restarts"; worker identity persists while sessions are disposable ("Polecats: persistent identity but ephemeral sessions"). Temporal's pi-temporal: "the transcript is the conversation state … We assume the process will die." **GOD:** state is split across Orca items (numbered separately on each machine), `worker-queue.json`, and chat memory, and the fence ties a worker to the chat run that started it (the `consumer_fenced` errors).

3. **Human gates are states in the tracker, not chat messages.** Symphony runs end "at a workflow-defined handoff state (for example `Human Review`)" (SPEC §2). Red Queen: `Spec Review` (human gate) … `Human Review` → merged. Factory Missions: you approve the plan, then Mission Control runs it ([docs](https://docs.factory.com/missions/overview)). **GOD:** grill, prototype and review page are prose rules, and the transcript shows GOD skipping them on items 166, 168, 57 and 48.

4. **Verification replaces line review, and it's a fresh agent, not the author.** pstack: "Verification is all you need"; in autopilot-full, "permission to merge comes from a root agent that aggregates independent verifiers. The owner's own opinion of its work does not count"; verification runs "at the owner's code-ready head SHA, and again on every later push that changes the patch"; the merge condition is "CI passes on a head freshly rebased onto trunk" (tenten write-up). Every app has a scripted verification CLI and a feature map ("Build the Lever"). The human samples the commit history in the morning and reverts. **This differs from the owner's 4 Dec rule ("head moving is not something we care about").** pstack re-verifies when the patch changes, not when the head moves because of a rebase.

5. **Isolated, pre-warmed, disposable environments instead of local worktrees.** Stripe devboxes are "cattle, not pets", pre-warmed, ready in 10 s, isolated, so agents run with full permissions (Part 2). Ramp runs Modal sandboxes from snapshots, with a warm pool and a snapshot again at the end (Ramp). poteto: "I would recommend against [worktrees] … uses a lot of storage … up to 10 agents"; she moved to cloud agents (Pt. 1). **GOD:** local worktrees on a Mac with 4 GB of free disk are the main capacity limit, and worktree cleanup broke critic jobs.

6. **Workers are scheduled by machine capacity, by code.** Gas Town has a "config-driven capacity governor for polecat dispatch". cpu-memory-guard (agenciaRSE) is a machine-wide queue with one heavy job at a time, run with nice 10; slots are OS file locks, "so a crashed job frees its slot" ([repo](https://github.com/agenciaRSE/cpu-memory-guard)). Temporal: a fleet of Workers on several machines; any Worker picks up a turn because the session file and a git bundle sit in shared storage. **GOD:** placement favours the machine the job asked for, the VM is used only after a HOLD, and items can't cross machines.

7. **Supervision is its own role with a patrol, not a reaction to every chat ping.** Gas Town has Witness (per project: detects stuck agents, triggers recovery), Deacon (patrols every project) and Refinery (a Bors-style merge queue that runs the gates and merges). pstack: "The root agent audits every owner hourly; an operator stop reaches every owner as a zero-writes order." **GOD:** every Orca nudge wakes the router's LLM (192 turns, 3 compactions in one chat).

## What this means for GOD (input to the grill)

- **Split GOD in two:** a small deterministic **daemon** (state machine, ledger, placement, retries, merge queue) and an LLM **front desk** (talks to the owner, makes judgement calls). This is Symphony, Red Queen and Stripe blueprints.
- **The 3 owner gates become states:** `grill → (prototype, UI only) → build → verify → review page → merge`. The daemon refuses to move a task past a gate without a recorded approval. To adopt this, the owner has to reverse the 3 Dec "scripts enforce nothing" rule, for these gates only.
- **One ledger outside Orca's per-machine item numbers** (git-backed like Beads, or a single SQLite or JSON file on one machine), keyed by a global task id. Orca items become a view of it, not the truth.
- **Worker identity in the ledger, sessions disposable:** don't depend on resuming a fenced chat. Start a fresh session from the ledger plus the branch, as Gas Town polecats and Temporal do.
- **Brother-vm as the default execution pool** (Stripe/Ramp: work runs off the laptop); the Mac only for pinned jobs (simulator, GUI). A cpu-memory-guard-style lock queue on each machine handles heavy jobs.
- **Verification beats review:** borrow pstack's per-app verification CLI and fresh verifier agents keyed to the patch.

## Caveats

- The pstack volumes are self-reported. The tenten article is a secondary write-up of the pstack repo and an interview. The Stripe and Ramp numbers are company blogs.
- grokbot.sh returned an empty page, so its claims are not used.
- The Symphony spec says in-memory scheduler state is not restored after a restart; it recovers from the tracker. That only works if the tracker is the single source of truth.

## Is there a ready-made product? (added 4 Dec, owner question at spec review)

What the owner needs, from the grill:
- R1: many projects.
- R2: Mac and brother-vm shared by capacity.
- R3: three owner gates, with a prototype preview for UI work.
- R4: workers run in Orca, visible to the owner, on Pi. No headless `claude -p`.
- R5: warm-worker reuse.
- R6: GitHub issues as the task record.
- R7: Orca cards as the owner's surface.

| Product | Has | Lacks |
|---|---|---|
| Red Queen ([README](https://github.com/odyth/red-queen)) | R1 (multi-repo workspaces), R6 (GitHub or Jira), R3 partly (phases and human gates declared in `redqueen.yaml`), macOS LaunchAgent, zero-token deterministic core | R2 (no remote hosts found), R4 (runs the `claude` or `codex` CLI itself, `pipeline.claudeBin`), R7 (its own web dashboard); whether a prototype phase with screenshots fits its gate model is not verified |
| OpenAI Symphony ([SPEC](https://github.com/openai/symphony/blob/main/SPEC.md)) | R2 (Appendix A: SSH worker hosts as a pool with a per-host cap), one authoritative state, handoff states such as `Human Review` | R6 (the reference uses Linear; ports add GitHub Projects), R4 (Codex app-server), R3 (one handoff state, not three gates) |
| skorokithakis/symphony ([repo](https://github.com/skorokithakis/symphony)) | GitHub Projects or Linear; runs OpenCode, OMP or pi; the tracker is the UI | R2, R3; bubblewrap sandbox (Linux), so no Mac |
| Gas Town ([repo](https://github.com/steveyegge/gastown)) | R1, merge queue (Refinery), watchdogs, a git-backed ledger | R2, R3 as gates, R4 (tmux and its own agents) |
| Factory Missions ([docs](https://docs.factory.com/missions/overview)) | plan approval, remote "Droid Computers" | R4 (Droid only, proprietary), R3 (no prototype or merge gate of the owner's) |
| Cursor cloud agents and Automations ([docs](https://cursor.com/docs/cloud-agent/automations)) | cloud parallelism, event triggers | merge is not in its toolset (forum), R2, R3, R4 |
| trillion-labs/claude-code-orchestrator ([repo](https://github.com/trillion-labs/claude-code-orchestrator)) | sessions across local and SSH machines | any pipeline or gates |

Finding: nothing ready-made meets R2 + R3 + R4 together. R4 alone rules out every runner listed, because each one starts its own agent CLI. Closest are Red Queen (pipeline, gates, GitHub, multi-repo) and the Symphony spec (two-machine pool).
