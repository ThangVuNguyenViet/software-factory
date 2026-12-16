---
name: visual-review
description: "Post-implement visual review composer. After a non-trivial PR is built and its diff-only checks pass, route it through upstream tools (ui-diff, impeccable or taste, visual-explainer, projections, floorplan) plus a fresh independent reviewer, and hand the owner one 60-second Go / No-Go. Runs beside the merge, not as a gate. Use for /visual-review, \"review page\", \"go/no-go\", \"visual proof\", or whenever a PR is ready."
---

# Visual review (composer)

Run **after** the build and the diff-only checks pass, on any non-trivial PR. Skip trivial copy or config fixes: one line saying what changed and which check passed is enough. It is not a merge gate: the PR merges on green diff-only checks, and this runs beside it so the owner keeps up. Findings land as a follow-up PR.

**Staleness:** if a commit lands after the review ran, mark the earlier evidence stale and re-run only the affected steps before handing off.

Every tool below is an upstream skill that cloud threads have: pinned copies in this pack (`skills.lock`), and taste-skill plus the `projections` CLI from the cloud setup script. Pick by `git diff --name-only origin/main...HEAD`.

## 1. UI files changed

1. **`ui-diff`**: before and after screenshots of the affected routes at desktop and phone width, with frozen clock, pixel diffs and measured style changes. For Flutter, its golden-test mode. In a cloud thread it cannot push its `ui-diff-assets` image branch, so build its local review page (`viewer.cjs`) and publish that page as an Artifact instead of posting images to the PR.
2. **Fresh independent reviewer**: a read-only subagent (`Agent`, `model: opus`, `effort: medium`) that never saw the build. It gets the goal in the owner's words, the diff, the check output and the ui-diff report. It runs `/impeccable critique` and `/impeccable audit` for existing app UI, or uses taste-skill (`/design-taste-frontend`) as the critique checklist for new or marketing surfaces, without building. Never both on one build. Fix P0 and P1 findings on the same branch, or in a follow-up when the PR already merged.

## 2. Backend, API, schema or cross-module structure changed

1. **`projections`**: deterministic before and after views of public APIs, DB schemas or dependencies. Keep the projection definitions out of the product repo: they live in software-factory under `projections/<repo>/`, passed with `--root` (create one with `projections init <id> --root <that folder>` the first time). Publish the comparison view as an Artifact.
2. **`visual-explainer`**, only when async queues, retries, webhooks or multi-step state machines change: one animated replay of 6 to 10 steps, with decision nodes as diamonds, traced strictly from `origin/main...HEAD` (its `diff-review` or `state-machine` command with `references/motion.md`). Its own visual check needs `playwright-core` and is skipped in cloud threads; check the published page instead. Never a generic "system flow" chart.
3. **`floorplan`**, only when the change spans services or repos: refresh the map, mark the touched path, and export one file with `node floorplan/serve.mjs --export --include flows,recent` to publish (its live server is not reachable from a cloud thread). Don't commit its `floorplan/` folder to the product repo.

## 3. Hand-off

Publish each generated page as an Artifact (never `xdg-open` on headless Linux; never a path only one machine can open). Then one short message:

1. **Go** or **No-Go**, and why, in one sentence.
2. Links to the pages.
3. The reviewer's open findings and what could not be checked (e.g. "the Mac-only suite did not run").
4. One line naming the defaults you assumed.

A finding that means redoing work is a lesson: note it where the next thread will see it (project memory), so redo trends to zero.

## Never

- ASCII drawings, Markdown tables or code blocks passed off as the visual.
- Pre-build mocks, diagrams or grills.
- Blocking `Stop` hooks from any of these tools (impeccable's installer offers one: this pack copies its skill only).
