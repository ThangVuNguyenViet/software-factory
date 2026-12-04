# Spec: GOD dispatcher — a task pipeline with three owner gates across the Mac and brother-vm

Spec issue: https://github.com/ThangVuNguyenViet/software-factory/issues/509

Status: approved at owner gate 2 on 4 Dec 2026 (ADR 0017: build our own, borrowing Red Queen's gate config and Symphony's host pool). Grill: 4 Dec 2026, rounds 1–4. Decisions: `docs/adr/0001`–`0016`. Words: `GLOSSARY.md`. Research: `docs/research/god-orchestrator-sota-261204.md`.

Screens affected: none. The owner sees Orca cards and GitHub issues, not a screen of ours.

## Interfaces & Seams

### Module boundaries

```text
┌ software-factory (git, tested) ─────────────────────────────────────────────┐
│  dispatcher/                       plain Python, no model calls              │
│    ledger.py     Task ledger on GitHub issues (read steps, approvals)       │
│    steps.py      the step machine: which step may move, gate refusals       │
│    place.py      placement Mac|brother-vm (reuses libexec/spill.py rule)    │
│    workers.py    the Orca seam: worker-start, run-use, send, worker-show    │
│    cards.py      card outbox: writes card files for the front desk         │
│    fmt.py        readable-format check for owner-facing text (ADR 0016)    │
│  bin/dispatch    CLI: tick | event | status | approve | doctor              │
│  bin/heavy       per-machine heavy-job queue (lock files, nice 10)          │
│  libexec/wt-cap  worktree cap and prune-on-merge (item 172)                 │
│  skills/batch-grill-me   + "Orca" section (ADR 0015, 0013)                  │
└──────────────────────────────────────────────────────────────────────────────┘
┌ ~/.orca/bots/god (GOD's home, outside git) ─────────────────────────────────┐
│  SOUL.md         shrinks to the front desk role (ADR 0006)                  │
│  .pi/extensions/god-router.ts   forwards nudges and worker mail to          │
│                  `bin/dispatch event`, posts outbox cards, records answers  │
│  bin/queue.mjs, review-gate.mjs, drain-loop.sh   retired after cut-over     │
└──────────────────────────────────────────────────────────────────────────────┘
```

The one seam we test at is `bin/dispatch` with fake `gh` and fake `orca` binaries on `PATH` (the pattern in `tests/test_merge_queue.py` and `libexec/gh-shim`). Everything behind it is driven through that CLI.

### Public types

```py
# dispatcher/ledger.py
Step = Literal["grill", "prototype", "build", "verify", "review", "merge", "done"]
Gate = Literal["grill", "prototype", "merge"]          # the three owner gates (ADR 0001)

@dataclass(frozen=True)
class Task:
    id: str                 # "<owner>/<repo>#<issue>", the global task id (ADR 0002)
    title: str
    step: Step              # from the label step:<name>; exactly one
    ui: bool                # label ui; turns the prototype gate on
    size: Literal["small", "normal"]   # label size:small -> one confirm round (ADR 0013)
    machine: Literal["local", "brother-vm"] | None   # label on:<machine>, set at first build start (ADR 0008)
    pinned: bool            # label pin: Mac only
    approvals: frozenset[Gate]         # labels approved:<gate>, each backed by an answer comment
    pr: str | None          # "<owner>/<repo>#<pr>" once opened
    patch_id: str | None    # `git patch-id` of the reviewed patch (ADR 0005)
    workers: tuple["WorkerRef", ...]   # from the ledger comment block <!-- dispatch:workers -->

@dataclass(frozen=True)
class WorkerRef:
    dispatch: str           # ctx_…
    run: str                # run_… (needed for run-use, ADR 0004)
    machine: str
    role: str
    finished_at: float | None
    context_tokens: int | None

def load(repos: list[str]) -> list[Task]: ...
def move(task: Task, to: Step, note: str) -> Task: ...     # refuses past a gate without approval
def record_approval(task: Task, gate: Gate, answer: str, by: str) -> Task: ...
```

```py
# dispatcher/steps.py
def next_action(task: Task, now: float) -> Action: ...
# Action is one of:
#   StartWorker(role, brief, machine) | ResumeWorker(ref) | PostCard(card) | Wait(reason) | Move(to)
# A gate step with no approval gives PostCard (once) then Wait; never Move.

# dispatcher/place.py
def place(task: Task, readings: dict[str, Capacity]) -> Literal["local", "brother-vm", "hold"]: ...
# pinned -> local only; task.machine set -> that machine; else the one with more headroom under its worker cap.

# dispatcher/workers.py   (the Orca seam; the only module that runs `orca`)
def start(role: str, brief_file: Path, machine: str, repo: str, branch: str | None, run: str) -> WorkerRef: ...
def resume(ref: WorkerRef, message_file: Path) -> None:    # always `run-use --id ref.run` first (ADR 0004)
def warm(ref: WorkerRef, now: float) -> bool:              # live, or finished < 1 h ago, or context < 50k (ADR 0014)

# dispatcher/fmt.py
def check(text: str) -> list[str]: ...   # empty = readable; else reasons, e.g. "paragraph of 143 words (max 60)"
```

```yaml
# dispatcher.yaml (in software-factory, read by bin/dispatch)
repos: [ThangVuNguyenViet/software-factory, Braise-Lab/carehub, Braise-Lab/paino, ThangVuNguyenViet/baron, ...]
machines:
  local:      { max_workers: 3, gate: "~/.orca/bots/god/bin/spawn-gate.sh local" }
  brother-vm: { max_workers: 6, gate: "~/.orca/bots/god/bin/spawn-gate.sh brother-vm" }
resume: { warm_minutes: 60, small_context_tokens: 50000 }
format: { max_paragraph_words: 60, max_card_words: 120, max_bullets: 5 }
worktrees: { local_cap: 12, vm_cap: 30 }
```

### Data flow

```text
 owner ──types──▶ GOD chat (front desk) ──gh issue create──▶ GitHub issue  [step:grill]
                                                                 │
   launchd every 10 min ─┐                                       ▼
   router extension ─────┴──▶ bin/dispatch tick/event ──▶ ledger.load ──▶ steps.next_action
                                     │                                       │
             ┌───────────────────────┼──────────────────────┬────────────────┘
             ▼                       ▼                      ▼
     workers.start/resume     cards.py outbox file     ledger.move
     (place → Mac | VM,       ~/.orca/bots/god/        (refused at a gate
      run-use first)          outbox/<task>.json        without approved:<gate>)
             │                       │
   worker_done mail ──▶ router ──▶ dispatch event     router posts the card (bot chat only)
                                                     owner clicks ──▶ router ──▶ bin/dispatch approve
                                                                       └─▶ label approved:<gate> + answer comment
```

## Problem Statement

The owner hands GOD work across projects and expects it to keep moving and to stop for him at exactly three points: the grill, a prototype preview for UI work, and the review page before merge. In practice (transcripts of 3–4 Dec):

- GOD skipped the grill and prototype on items 166, 168, 57 and 48. The gates are prose in SOUL.md and nothing enforces them.
- Work stalls on plumbing errors:
  - `consumer_fenced` on resumes;
  - "Only a bot writes items" when the queue started work from outside a bot chat;
  - item numbers that differ on each machine;
  - critic jobs aimed at deleted worktrees.
- Brother-vm sits idle while the Mac holds on 4 GB of free disk.
- GOD can't read files or run commands, so it guesses and is sometimes wrong (carehub#1114).
- Its rules changed about 17 times in 26 hours.
- Cards and reports are unreadable walls of text.

## Solution

A small, tested, non-LLM **dispatcher** in software-factory owns the pipeline. Each task is a GitHub issue whose label says its step. The dispatcher:

- moves a task forward;
- starts or resumes workers on the Mac or brother-vm;
- writes a card when an owner gate is reached, and refuses to move past the gate until the approval is recorded.

**GOD's chat becomes the front desk.** It:

- takes the owner's requests and files them as tasks;
- posts the cards (only a bot chat can);
- records the owner's answers to the issue;
- answers status questions.

Orca nudges and worker mail go to the dispatcher and no longer wake the model. Everything the owner reads follows one short format, and plain code checks it.

## User Stories

1. As the owner, I want every task to stop for my grill answers before any build starts, so that nothing is built on a guess.
2. As the owner, I want a small task to need only one confirm click, so that trivial work does not cost me a full interview.
3. As the owner, I want UI work to stop at a prototype preview with screenshots on the card, so that I see the screen before code is written.
4. As the owner, I want a PR to stop at its review page with Merge / Send back / Hold, so that I decide every merge.
5. As the owner, I want work to continue on its own between those three stops, so that I don't have to say "go".
6. As the owner, I want a task I approved to restart by itself after a crash, a Mac restart or a new GOD chat, so that nothing is lost when a session ends.
7. As the owner, I want work spread across the Mac and brother-vm by free capacity, so that both machines are used.
8. As the owner, I want simulator, signed-build and browser work to stay on the Mac, so that it runs where it can.
9. As the owner, I want a task to stay on the machine where its build started, so that its worktree and warm worker are reused.
10. As the owner, I want warm workers resumed instead of started fresh when that's cheaper, so that I save tokens.
11. As the owner, I want a cold, large worker replaced by a fresh session from the issue and branch, so that I don't pay for 150k uncached tokens.
12. As the owner, I want a resume never to fail because of an Orca Run mismatch, so that follow-ups reach the right worker.
13. As the owner, I want a PR re-verified only when its patch changes, not when it's rebased, so that rebases don't trigger new reviews.
14. As the owner, I want the implementor to decide whether a PR needs a verifier, so that small PRs skip it and big ones get one.
15. As the owner, I want each grill round as one Orca card with one question per decision and my recommended option marked, so that I can answer quickly.
16. As the owner, I want unanswered grill questions re-posted with the next round, so that none are lost when Orca replaces the open set.
17. As the owner, I want every card to start with what happened or what's needed, in at most 5 bullets, so that I can read it at a glance.
18. As the owner, I want ids, hashes and paths on one `Refs:` line at the bottom, so that they don't break up the text.
19. As the owner, I want full worker reports attached as files, so that the card stays short and the detail is one click away.
20. As the owner, I want card and link titles to be the PR or task title, so that I never see raw spec markers.
21. As the owner, I want a worker report that breaks the format bounced back to the worker, so that GOD doesn't spend tokens rewriting it.
22. As the owner, I want heavy builds and tests on each machine to run one or two at a time at low priority, so that my Mac stays usable.
23. As the owner, I want worktrees capped and deleted after merge, but never with unpushed work, so that the disk stops filling up.
24. As the owner, I want `bin/dispatch status` to show every task, its step, machine and what it waits on, so that the record answers "what's running".
25. As the owner, I want GOD's chat to answer status from that record, not memory, so that it stops being wrong about merged PRs.
26. As the owner, I want a task's history (steps, approvals, workers) on its GitHub issue, so that either machine and any new session can see it.
27. As the owner, I want a held task to start by itself when capacity frees up, so that holds don't need me.
28. As the owner, I want GOD's rules to stop changing as SOUL.md edits, because the behaviour lives in tested code, so that a fix stays fixed.
29. As a worker, I want my brief to carry the task, branch and gate answers, so that a fresh session can continue without the old chat.
30. As a worker running a grill, I want to write the round to a file the front desk posts unchanged, so that my questions reach the owner as I wrote them.
31. As GOD's front desk, I want the dispatcher to hand me only cards to post and answers to record, so that my context stays small.
32. As the dispatcher, I want one authoritative state read from the issues on every tick, so that restarts recover without a database.

## Implementation Decisions

- **Language and home:** Python 3.9+ in software-factory (`dispatcher/`, `bin/dispatch`), git-tracked and tested like `libexec/merge_queue.py`. This replaces `~/.orca/bots/god/bin/queue.mjs` (786 lines, outside git).
- **Task ledger:** GitHub issues in each project repo (ADR 0002).
  - Labels: `step:<step>` (exactly one), `approved:<gate>`, `ui`, `size:small`, `pin`, `on:<machine>`.
  - Each approval label goes with an answer comment that quotes the owner's reply and the date.
  - Worker refs live in one comment holding a `<!-- dispatch:workers -->` JSON block, which the dispatcher edits in place.
  - The task id is `<owner>/<repo>#<n>`.
  - The `step:` and `approved:` labels are created in each repo on first run.
- **Step machine:** grill → prototype (only with `ui`) → build → verify (only when the implementor's `critic-decide` says big) → review → merge → done.
  - A docs-only PR (only `*.md`, `docs/` or `plans/` files) skips the review page and the merge gate and merges automatically (ADR 0018).
  - `ledger.move` refuses `grill→prototype/build`, `prototype→build` and `review→merge` without the matching `approved:` label (ADR 0001).
  - Everything else is advice, as today.
- **Orca seam:** only `workers.py` runs `orca`.
  - Every resume runs `orchestration run-use --id <run>` first (ADR 0004).
  - New workers join one long-lived dispatcher Run per machine, started with `--run`, so a new GOD chat changes nothing.
  - Resume vs fresh follows ADR 0014: live, finished under 60 minutes ago, or context under 50k → resume; otherwise fresh from the issue and branch.
- **Placement** (ADR 0003, 0008):
  - Pinned → Mac.
  - `on:<machine>` set → that machine.
  - Otherwise the machine with more headroom under its `max_workers`, read through the existing `spawn-gate.sh` and the `libexec/spill.py` rule.
  - `on:<machine>` is written at the first build start.
- **Front desk** (ADR 0006, 0012):
  - The `god-router.ts` extension forwards Orca nudges and worker mail to `bin/dispatch event`.
  - It posts outbox cards with `orca bot item set --status needs-you --ask … --option … --recommended … --file …` and turns the owner's reply into `bin/dispatch approve`.
  - SOUL.md shrinks to: take requests, file tasks, answer status from `bin/dispatch status`, and decide only what's routed to it (scope, money, production).
- **Cards:** the dispatcher and workers write card JSON (context, asks, options with detail, recommended, files, refs); the front desk posts it word for word.
  - One grill round is one card (ADR 0015); unanswered asks are carried into the next round.
  - One Orca item per task, titled with the task title (ADR 0016).
- **Format check:** `fmt.check` runs on every card and relayed report.
  - It flags paragraphs over 60 words, inline "(1) (2)" lists, more than 5 bullets, cards over about 120 words, and ids, hashes or paths outside the `Refs:` line.
  - A failing worker report goes back to the worker once, with the reasons.
  - It uses only line breaks and `- ` bullets until Markdown rendering is confirmed.
- **Grill skill:**
  - `skills/batch-grill-me` gains an "Orca" section: a round is written to `outbox/<task>-grill-<n>.json` in the card shape.
  - A `size:small` task gets one confirm round (the restated task and plan).
  - The core loop points to `grilling` instead of repeating it.
  - `grill-with-docs` gets a "replaced by batch-grill-me" note.
- **`~/AGENTS.md`:** the "Deep dive: worker …" first line moves to the `Refs:` line (ADR 0016), and the worker rules point at the format.
- **Heavy jobs:** `bin/heavy <name> -- <cmd>` holds one or two slots of OS file locks per machine and runs the command at nice 10. The verify and build roles call it for builds, test suites and browser runs (ADR 0010).
- **Worktrees:** `libexec/wt-cap` keeps each machine under its cap. It deletes a worktree only when its PR has merged and `git status` and `git log @{u}..` are both empty (ADR 0011, item 172).
- **Triggers:** `bin/dispatch tick` runs:
  - on each forwarded event;
  - once at login (launchd);
  - every 10 minutes from launchd, for reconciliation and holds.

  No model call is ever made from a tick.
- **Cut-over:**
  1. Run the dispatcher read-only (`--dry-run`) next to `queue.mjs` for one day.
  2. Move the open items to issues with `bin/dispatch adopt <item>`.
  3. Turn `queue.mjs` drain off.
  4. Keep the `.pre-*` backups for a week, then delete them.

## Testing Decisions

- A good test drives `bin/dispatch` the way the router and launchd do, with fake `gh` and `orca` on `PATH` that record calls and return canned JSON. It checks visible results: labels changed, cards written, `orca` command lines run. It never checks internal functions.
- Tests to write:
  - **Gate refusal:** a task at `step:grill` without `approved:grill` never gets `step:build`, whatever the events say.
  - **Gate pass:** `bin/dispatch approve` adds the label, the answer comment, and the next start.
  - **Small task:** `size:small` gets a single confirm card.
  - **UI:** with `ui`, the prototype gate is required; without it, the gate is skipped.
  - **Resume:** `run-use` comes before `send` every time. The warm, cold and small cases follow ADR 0014.
  - **New chat:** a simulated new GOD chat (a different caller) still resumes a worker in the dispatcher Run.
  - **Placement:** pinned stays local, sticky machine, the more-headroom choice, both machines held → wait, then start on the capacity event.
  - **Re-verify:** a rebase with the same `git patch-id` gives no new verify; a changed patch does.
  - **fmt.check:** item 159's real comments fail, and a well-formed card passes.
  - **Cards:** a grill round of 4 asks becomes one card; 2 unanswered asks carry into round 2.
  - **Recovery:** delete the dispatcher's temp state, tick again, and get the same actions from the issues alone.
  - **heavy and wt-cap:** slot locking frees on crash; wt-cap refuses a worktree with unpushed commits.
- Prior art: `tests/test_merge_queue.py` (a scripted queue, never starts an agent), `tests/spawn-gate.test.mjs` (fixed capacity readings), `tests/test_critic_decide.py`, and `libexec/gh-shim`.
- Before the cut-over, replay the 3–4 Dec failures as fixtures. Each must end in a correct state or a clear Wait, never an error:
  - `consumer_fenced` on items 153 and 45;
  - "Only a bot writes items" on the 11:57 starts;
  - `selector_not_found` on the item 32 and item 172 critic jobs;
  - the VM worker on Mac item 200.

## Out of Scope

- Replacing Orca, or running workers in cloud sandboxes (Stripe/Ramp style). Worth a later look, given poteto's warning that worktrees eat disk.
- Moving tasks to Linear (item 156 stays about milestones).
- Auto-merge without the owner (pstack autopilot-full). The merge gate stays the owner's.
- Per-app verification CLIs and feature maps (pstack's "Build the Lever"). Their own effort, per repo.
- Changing the review page builder (`bin/ship review-page`).
- Running the dispatcher on brother-vm (ADR 0009).

## Further Notes

Facts to check in the first ticket; each changes a detail, not the design:

- Can `god-router.ts` handle a mail without waking the model? If not, the extension answers with a one-line no-op, and we measure the token cost.
- Does Orca render Markdown in item comments? If so, `fmt.py` allows `**bold**` and tables in the `Refs:` line.
- Do `orchestration gate-create` decision gates, which WORKFLOW.md step 8 uses today, show to the owner like Needs-you cards? If they do and workers can create them, they may replace some card posting by the front desk. ADR 0012 stands until then.
- The 10-minute launchd reconciliation is allowed (owner, 4 Dec, ADR 0017).
- `sdlc/WORKFLOW.md` steps 4–9 and each repo's AGENTS.md managed block (`bin/sdlc sync write`) must be updated to name the dispatcher and the three owner gates as enforced.

Large work: after approval, `/to-tickets` splits it, roughly:

1. ledger and step machine;
2. Orca seam (run-use, warm rule);
3. placement;
4. cards and fmt;
5. router extension and SOUL.md;
6. heavy and wt-cap;
7. skills, AGENTS.md and WORKFLOW.md;
8. cut-over and replay fixtures.
