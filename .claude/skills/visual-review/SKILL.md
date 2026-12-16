---
name: visual-review
description: "Hand a finished, non-trivial PR to the owner for a 60-second Go / No-Go: a fresh independent review on the diff, then one page with the verdict, desktop and phone screenshots of changed screens, and a clickable graph of the system change. Use when a PR is ready for the owner, or for /visual-review, \"review page\", \"go/no-go\", \"visual proof\" or \"ship review\". Skip for trivial fixes."
---

# Visual review

The owner keeps up by looking, not reading, in about a minute, from whatever window he is in. Build the real thing first; this skill runs after it is built and checked, never before. It is not a merge gate: it runs beside the merge, and findings land as a follow-up PR.

Commands below run from the product repo's checkout; `$VR` is this skill's folder (the directory holding this SKILL.md). Run `pnpm install --dir "$VR/scripts"` once.

## When

- **Trivial** (typo, copy, config bump, a one-file fix with a test): no page. One line in the reply: what changed, the check that passed.
- **Non-trivial**: steps 1 to 4 below.

## 1. Screens, only when UI changed

Desktop (1440) and phone (390) pictures of every changed screen, before and after, placed in the app flow.

- If the repo has its own atlas command (baron `pnpm ui:review`, a Flutter golden run), use it: it writes `ui-atlas.json`.
- Otherwise serve the base and the head builds and run `node "$VR/scripts/shoot.mjs" --config screens.json --dir <dir>` (format at the top of `shoot.mjs`). Include the screens next to the changed ones so the change is seen in place. It exits non-zero when a head screen did not load: fix the build or the path, never hand off a missing screen as removed.
- A user flow that changed gets a short recording too (Playwright `recordVideo`), when the owner would otherwise have to imagine the steps.

## 2. Fresh independent review

Spawn one read-only reviewer with no build history (`Agent`, `model: opus`, `effort: medium`). Give it only: the PR's goal in the owner's words, `git diff origin/main...HEAD`, the diff-only check output, and the pictures from step 1. Not your reasoning, not your conclusions. Ask for: bugs, missed asks, security, and for UI a critique with `/impeccable` (existing app UI) or `/taste` (new or marketing surface) when those skills are present. Fix every finding you agree with, re-run the diff-only checks (and step 1 if UI changed), and keep the ones you reject with one line of why.

## 3. System, when structure changed

Write `<dir>/system.md`: one `#` heading per graph, a caption line, a Mermaid flowchart (`:::changed` for what the PR changes, `:::context` for today's callers, inputs and outputs around it), and a `nodes` block mapping each node to the files it covers (`fetch: scripts/recsys.mjs:10-42`). Draw from `git diff --stat`, not from memory. Workflow, dataflow or architecture, whichever the change is about. A state machine change adds a `/statechart` model when one exists.

For a graph derived from the code (TypeScript or Python imports, Drizzle schema, Fastify routes, Terraform), a repo can declare layers under `design.layers` in an optional `ship.json` at its root; then `node "$VR/scripts/design-diff.mjs" --repo . --base origin/main --report <dir>` writes Mermaid to reuse in system.md. The same file's `ui.globs` tells the page which hunks are UI (shown as screens, not code). Without `ship.json`, write the graph by hand from the diff.

## 4. Build, publish, hand off

```sh
node "$VR/scripts/review-page.mjs" review --dir <dir> --git . --base origin/main --head HEAD --pr <n>
```

The page is self-contained and offline: Screens (click a changed screen for before beside after) and System (click a node for its hunks; every unclaimed hunk lands in "Other changes"). Archify draws the graphs when installed; without it Mermaid is inlined and the graph stays clickable.

Publish `<dir>/index.html` as an Artifact (or attach it where the owner reads replies), and open the hand-off with:

1. **Go** or **No-Go**, and why, in one sentence.
2. The page link.
3. The reviewer's open findings and anything not checked (e.g. "the Mac-only suite did not run").
4. The PR link.

The owner may answer with a one-line steer. A finding that means redoing work is also a lesson: note it where the next thread will see it.

## Never

- ASCII drawings, Markdown tables or code blocks passed off as the visual. The graph is clickable or it is not there.
- UI code on the page: UI is judged from the screenshots.
- Private URLs, tokens or customer data on the page or in the pictures.
- A pre-build mock, diagram or grill to get approval. This skill is after the build only.
