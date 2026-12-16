---
name: visual-review
description: "Post-implement visual review composer. Leads with a before/after screenshot atlas of every affected screen at desktop and phone width (ui-diff). After a non-trivial PR is built and its diff-only checks pass, route it through upstream tools (ui-diff, impeccable or taste, visual-explainer, projections, floorplan) plus a fresh independent reviewer, and hand the owner one 60-second Go / No-Go. Runs beside the merge, not as a gate. Use for /visual-review, \"review page\", \"go/no-go\", \"visual proof\", or whenever a PR is ready."
---

# Visual review (composer)

Run by the **builder that implemented the work**, while its context is warm, right after the diff-only checks pass, on any non-trivial PR. Skip trivial copy or config fixes: one line saying what changed and which check passed is enough. It is not a merge gate: the PR merges on green diff-only checks, and this runs beside it so the owner keeps up. Findings land as a follow-up PR.

**Incremental, never from scratch:** draw only what the diff touches and the nodes around it (the screens one link away, the modules one call away). Unchanged screens and nodes reuse the last pictures, kept in the project files under `atlas/<repo>/` (one file per screen at main, refreshed by the PR that changes it).

**Staleness:** if a commit lands after the review ran, mark the earlier evidence stale and re-run only the affected steps before handing off.

Every tool below is an upstream skill that cloud threads have: pinned copies in this pack (`skills.lock`), and taste-skill plus the `projections` CLI from the cloud setup script. Pick by `git diff --name-only origin/main...HEAD`.

## 1. UI files changed: the screenshot atlas comes first

The owner reads the atlas before anything else: every affected screen, before and after, at desktop (1440) and phone (iPhone 13), with the pixel diff and the measured style and flow changes. Build it with `ui-diff`, show it first, and keep the rest of this skill secondary.

1. **Config.** The product repo's ui-diff config lives here in software-factory, at `ui-diff/<repo>.json`, never in the product repo (pass it with `--config`). It names the dev command, the ready path and the routes always worth a look. If the repo has no config yet, write one and add it to this pack in the same PR.
2. **Pick the screens.** Run `routes.cjs --base <base> --head <head> --log` from the ui-diff skill, then add the screens the diff touches that it can't find (hash routes, states behind a click: use `actions` on a route). List each affected screen you could not reach; it goes under **Not checked**. When the repo keeps a screen graph (CareHub: `docs/ui/screen-flow.yaml`, each screen with its `route`, `click` and `states`), take the changed screens plus the screens one `to` link away, and turn each route and its clicks into a ui-diff route with `actions`.
3. **Run it** from the product repo's checkout, which should be at fresh main:
   `bash <ui-diff>/scripts/run.sh --config <software-factory>/ui-diff/<repo>.json --base <PR base sha, or origin/main> --head <PR head sha> --routes "<extra routes>" --keep`.
   Base and head each get a worktree and a server; ui-diff freezes the page clock at one instant for both, seeds `Math.random`, re-loads changed screens on base to strip noise, and runs axe and the layout checks. In a cloud thread this uses the image's headless Chromium through the kit the cloud setup script installs; nothing downloads.
4. **Read and write.** Read `.ui-diff/report/measured.md` first, open the zoom images, check every "possible problem" against the live page before calling it a bug, then write `.ui-diff/report/summary.md` (What changed, Worth a look, Not checked) and run `viewer.cjs --report .ui-diff/report` so the summary sits on top of the page.
5. **Publish the atlas** as one Artifact: `index.html` plus every image it references (`before/`, `after/`, `diff/`, `zoom/`), with the artifacts tool's `publish_files`. Keep a copy under the project files. A cloud thread can't push ui-diff's `ui-diff-assets` image branch, so don't post images to the PR.
6. **Refresh the atlas folder**: copy each changed screen's head picture over its file in `atlas/<repo>/`, so the next PR starts warm.
7. **Fresh independent reviewer**, after the atlas: a read-only subagent (`Agent`, `model: opus`, `effort: medium`) that never saw the build. It gets the goal in the owner's words, the diff, the check output and the atlas. It runs `/impeccable critique` and `/impeccable audit` for existing app UI, or uses taste-skill (`/design-taste-frontend`) as the critique checklist for new or marketing surfaces, without building. Never both on one build. Fix P0 and P1 findings on the same branch, or in a follow-up when the PR already merged.

For Flutter, ui-diff's golden-test mode (`--snapshots`) gives the same atlas from goldens.

## 2. Backend, API, schema or cross-module structure changed

1. **`projections`**: deterministic before and after views of public APIs, DB schemas or dependencies; its comparison view opens on the changes and the items around them. The definitions live in software-factory under `projections/<repo>/<id>/`, never committed to the product repo. `--root` outside the product repo does not work (the CLI resolves revisions and input paths in the root's own repo), so copy them into the checkout for the run and remove them after: `mkdir -p .github/projections && cp -r <software-factory>/projections/<repo>/* .github/projections/`, then `projections compare <base>..<head> -p <id> --html <out>/api.html`, then `rm -rf .github/projections`. A new definition: `projections init <id> --extractor <built-in>` there, then move its folder into the pack. `projections explore --list` names the built-ins that fit.
2. **`visual-explainer`**, only when async queues, retries, webhooks or multi-step state machines change: one animated replay of 6 to 10 steps, with decision nodes as diamonds, traced strictly from `origin/main...HEAD` (its `diff-review` or `state-machine` command with `references/motion.md`). Render with `node <visual-explainer>/kit/render.mjs <name>.src.html` and fix every ✗ it lists (the cloud setup script installs the `playwright-core` its check needs). Never a generic "system flow" chart.
3. **`floorplan`**, only when the change spans services or repos: refresh the map, mark the touched path, and export one file with `node floorplan/serve.mjs --export --include flows,recent` to publish (its live server is not reachable from a cloud thread). Don't commit its `floorplan/` folder to the product repo.

## 3. Hand-off

Publish **one** Artifact for the PR: an `index.html` with the verdict on top and a section per page, each page in an iframe with an "Open full page" link, in this order: the screen atlas (`ui/index.html` and its images), the behaviour replay (`flow.html`), the projections comparison (`api.html`), the floorplan export. Never `xdg-open` on headless Linux; never a path only one machine can open. Then one short message:

1. **Go** or **No-Go**, and why, in one sentence.
2. The atlas link first when UI changed, then the other pages.
3. The reviewer's open findings and what could not be checked (e.g. "the Mac-only suite did not run").
4. One line naming the defaults you assumed.

A finding that means redoing work is a lesson: note it where the next thread will see it (project memory), so redo trends to zero.

## Never

- ASCII drawings, Markdown tables or code blocks passed off as the visual.
- Pre-build mocks, diagrams or grills.
- Blocking `Stop` hooks from any of these tools (impeccable's installer offers one: this pack copies its skill only).
