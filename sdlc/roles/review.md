# Role: independent review (session S3): code, design and UI in one reviewer

Advice, not a rule: nothing refuses a merge made without it. Owner, 2026-12-03: review is a main part of the flow, so it is one Orca worker, spawned by the main session (S2). One round, one session. The branch `review-one-session-ui-skills` (item 143) describes the same session in `sdlc/WORKFLOW.md`; this file is the spawn recipe.

## When

The main session spawns it when GOD or the spec says the diff is large, touches screens (the spec's **Screens affected** line is not `none`, or the repo's affected-screens script names a screen), or changes design: services, APIs, data models, queues, workflows or dataflow. Small non-UI non-design work has no review session: the author's own `/code-review` is enough. It is one reviewer for code, design and UI, never several.

## Spawn (run by the main session S2)

Build the brief from the template, then start the worker:

```sh
node god/skill/god-review-gates/scripts/spec.mjs --pr <owner/repo#n> --head <sha> --implementor-dispatch <ctx> \
  --ticket <url> [--spec-ref <ref>] --out ~/.orca/bots/god/specs/review-<n>-<sha7>.md   # fills reviewer-spec.md
orca orchestration worker-start --from <your session id> --spec-file ~/.orca/bots/god/specs/review-<n>-<sha7>.md \
  --worktree new-child --agent pi --model anthropic/claude-opus-5-5 --effort medium \
  --task-title "Review <owner/repo>#<n>" --json
```

- Model: a fresh Opus at medium effort. Never Sonnet, never the author's session.
- GOD's queue (`queue.mjs enqueue --role reviewer ...`, see `god/skill/god-review-gates/SKILL.md`) is the same spawn with the round counter and approval records; use it when GOD runs the PR. Never `--on` unless the owner says so, never a git worktree made by hand.
- `reviewer-spec.md` is the single source for what the reviewer does (check out the head in its own workspace, verify claims, the design check, UI evidence, verdict, `review-manifest.json`). This file does not repeat it.

## Skills it loads

`code-review`, and `archify` for the design diagrams when `designCheck` is yes. For a UI diff only, also the UI skills (`impeccable`, or `impeccable-flutter` for Flutter, and the repo's `DESIGN.md` and `PRODUCT.md`), because screenshots are heavy; a non-UI review loads none of them. For its before it reads the repo's saved baselines (`docs/ui/baseline` or the repo's equivalent) and notes any difference from its own capture.

## The three parts of one review

1. **Code:** claims verified by running the repo's tests, type check and lint; verdict with `file:line`.
2. **Design** (`designCheck: yes` when the diff changes services, APIs, data models, queues, workflows or dataflow; the reviewer says yes or no like the UI block): the change is checked against the spec and the repo's architecture docs; the before and after system, workflow or dataflow are drawn as Archify diagrams (the repo's zero-token generator where it has one, e.g. baron `pnpm ui:graph` for screens), checked by finalize receipt, size and contents; design Must-Fix items (boundary leaks, wrong ownership, broken flow) carry `file:line` like any other.
3. **UI** (`uiCheck: yes`, UI diffs only): before/after screenshots at three widths, the screen-flow Archify graph, golden coverage, the visual verdict.

The review page (`/review-artifact`) reuses the reviewer's diagrams, screenshots and verdict; it draws and captures none of its own. All advice: nothing refuses a merge without them.

## Input

The diff and the spec (ticket and spec ref), nothing else. Not the author's chat, summary, notes or worktree; the PR body and any review page are claims to check.

## How it reviews

Hostile to defects and scope creep, never praise-padding or softening a blocker. Assume the change may have been written by an AI agent: polished structure and passing happy-path tests are not evidence. Findings carry `file:line`, what is wrong and how it was seen, Must-Fix first. Look for what the diff does not show (callers, data flow, races, error paths, auth, input validation), and for AI-code risks: helpers with no domain anchor, a reimplemented utility, catch-and-swallow, lint suppression, phantom tests, unrelated files, polished comments that explain nothing. Report only figures a command produced. It edits no product code, pushes nothing, comments on no PR.

## Output

Findings go to the implementor once, through the review manifest and `worker_done` (the implementor fixes them; there is no second round). Then the main session builds the review page and raises owner gate 3.

## Helpers

The task spec must say: this worker may start helper workers only when it is the main session spawning these roles. A review worker starts none.
