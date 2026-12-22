---
name: visual-review
description: "Post-implement visual review: one command builds the owner's page for a PR, with the before/after screen atlas (ui-diff) first, then the screen graph with real screenshots and the structure diffs (projections), then a behaviour replay (visual-explainer) when a flow changed. Run by the builder that did the work, beside the merge, not as a gate. Use for /visual-review, \"review page\", \"go/no-go\", \"visual proof\", or whenever a non-trivial PR is ready."
---

# Visual review

Run by the **builder that implemented the work**, while its context is warm, right after the diff-only checks pass, on any non-trivial PR. Skip trivial copy or config fixes: one line saying what changed and which check passed is enough. It is not a merge gate: the PR merges on green diff-only checks, and this runs beside it so the owner keeps up. Findings land as a follow-up PR.

**Incremental, never from scratch:** the page draws only what the diff touches and what sits next to it. Unchanged screens reuse the pictures kept in the project files under `atlas/<repo>/`, which every run refreshes.

## 1. One command (the scripted part: spend no tokens on it)

From the product repo's checkout at fresh main, with both commits fetched:

```sh
bash <software-factory>/.claude/skills/visual-review/scripts/review.sh --repo <repo> --base <PR base sha> --head <PR head sha> \
  --out <folder> [--routes "<screens the diff touches that ui-diff can't find>"]
```

It runs, and writes into `<folder>`:
- **`ui/`**: ui-diff on the affected screens at desktop (1440) and iPhone 13, base vs head, clock frozen, noise re-checked, axe and layout checks. Config: software-factory `ui-diff/<repo>.json`. Skipped when the repo has none (or `--no-ui`).
- **`<id>.png` per projection** in software-factory `projections/<repo>/`, skipped when none of its files changed (its interactive `<id>.inspector.html` stays local: it needs a web worker, which an Artifact page blocks). A projection with `attach_pictures.py` (the screen flow) gets each screen's picture from the atlas and this run's captures, and draws the flow around the change: the screens that open a changed screen on the left, the changed screen in the middle with Before and After, the screens it opens on the right, each arrow named by what a person presses (A → **B** → C). A screen counts as changed when its links changed or ui-diff's before and after pictures differ beyond noise. When the projection has `flow_page.py`, the page embeds `<id>-flow/index.html` instead: the same flow, interactive (click any screen to focus it, Back, Before/After/Side by side, Desktop/Phone, click a picture for full size), with 2x pictures as WebP.
- **`index.html`** from `templates/review-index.html`: verdict and summary blanks, then a section per page in the owner's order (screens, screen flow, behaviour, structure).
- **`publish.txt`**: every file to publish.

Takes about 4 to 5 minutes for CareHub (two harness builds, then a TypeScript API extraction). Projection definitions are copied into the checkout's `.github/projections/` for the run and removed after; never commit them to the product repo.

## Screenshots and the three UI skills for a UI PR (scripted)
Never retake pictures or run the skills by hand:
```sh
PATH=/usr/lib/postgresql/16/bin:$PATH node .claude/skills/visual-review/scripts/shots.mjs --repo carehub --checkout <checkout> --out /mnt/project-files/<pr-folder> --cache /mnt/project-files/shots-cache
bash .claude/skills/visual-review/scripts/ui-review.sh /mnt/project-files/<pr-folder> --checkout <checkout>
```
`shots.mjs` takes the screens in `ui-diff/<repo>-states.json` (each at 1440 and 375 px, English and Vietnamese) and reuses the pictures of any screen whose files did not change; add a screen or its files to that json. The three UI skills are in this pack (attached repo, no setup script needed): `/impeccable`, `/design-taste-frontend` (the taste skill; there is no `/taste`) and `/design-os` (a CLI router, so its review is by its audit gates on the pictures). `ui-review.sh` runs them side by side with `claude -p` and writes `review-<skill>.md` and `summary.md`, which says which ran. A cloud container's `claude` CLI is not signed in, so there run the same review with three subagents instead: `bash ui-review.sh <folder> --dry-run` prints each skill's prompt and report path; give each prompt to one `Agent` (read-only apart from writing its report), then write `summary.md` from the three reports (which ran, findings count; a skill that failed to load is "did not run"). Quote `summary.md` in the PR and the merge card.

## 2. What only the agent does (keep it short)

1. Read `ui/measured.md` (Possible problems first) and the zoom images; check any "possible problem" on the live page before calling it a bug. Write `ui/summary.md` (What changed, Worth a look, Not checked) and run `node <ui-diff>/scripts/viewer.cjs --report <folder>/ui`.
2. Only when async queues, retries, webhooks or a state machine changed: one visual-explainer replay of 6 to 10 steps from `origin/main...HEAD` (its `diff-review` command, `references/motion.md`, decision nodes as diamonds), rendered with `node <visual-explainer>/kit/render.mjs` until it shows no ✗, saved as `<folder>/flow.html`; then `review.sh ... --page-only` to add it to the page.
3. Fill `index.html`'s VERDICT and SUMMARY comments, and a WHY comment per section where a finding needs saying.
4. **README graphs**: the product repo's README shows its screens, architecture and data flow as Mermaid, so the owner sees the system on GitHub. When the PR changes the screen list, regenerate the Screens blocks with `python3 scripts/readme-screens.py docs/ui/screen-flow.yaml` (overview) and `--group App` (inside the app); when it adds or moves a service, a container or a step of the main data flow, edit those graphs by hand. Same PR, no workflow or skill names in the README.
5. Publish `<folder>` as **one** Artifact with `publish_files` (each line of `publish.txt`, served at that path), and keep a copy under the project files. Then put a short page on the PR itself: the verdict, the pictures that matter (before beside after, with alt text), what was not checked, and the link to the full page.
   ```sh
   python3 <software-factory>/.claude/skills/visual-review/scripts/github_page.py <owner/repo>#<PR> --name "Visual review" --commit <the sha you reviewed> page.html
   ```
   It lands in the PR's Artifacts tab, tied to that commit, and a second run saves a new version. After you push fixes, review and publish again: GitHub lists only pages for the newest commit. It refuses a public repository; there, give the full page's link in the thread and not on the PR. "nothing published" means the page or the command needs fixing. Only when GitHub itself refuses (this is a public preview), say so in one line and give the full page's link as before; never hold a merge for it.
6. **Fresh independent reviewer**: a read-only subagent (`Agent`, `model: opus`, `effort: medium`) that never saw the build gets the goal in the owner's words, the diff, the check output and the page. It runs `/impeccable critique` and `/impeccable audit` for existing app UI, or uses taste-skill (`/design-taste-frontend`) as the checklist for new or marketing surfaces. Never both. Fix P0 and P1 findings on the branch, or in a follow-up when the PR already merged.

## 3. Hand-off

One short message: **Go** or **No-Go** and why in one sentence, the page link, the open findings and what could not be checked, and one line naming the defaults you assumed. A finding that means redoing work is a lesson: note it in project memory, so redo trends to zero.

**Staleness:** if a commit lands after the review ran, re-run `review.sh` on the new head.

## Adding a repo

- `ui-diff/<repo>.json`: dev command (`{port}`), ready path, routes always worth a look, named by the screen ids of the repo's screen graph so pictures land in the atlas under those names.
- Build the whole atlas from a checkout at main: `review.sh --repo <name> --seed-atlas` (about 12 minutes for CareHub). It photographs every screen in `docs/ui/screen-flow.yaml` that has an address, after its `click`s, and each of its `states` (an open card, tab, menu or detail) as `<screen>--<state>`, plus the config's `atlas.extra` pages, at desktop and phone width, on the repo's test data with the switches in `atlas.switchesFrom` on (`scripts/atlas.py`). It writes `<atlas>/index.html`, a page listing each screen and state with both widths and the screens it could not show, and moves pictures no screen names any more to `<atlas>-retired/` (a capture that fails keeps its last picture, marked on the page). Re-run it when screens change; each review keeps the pictures it takes fresh in between. To photograph a new detail state, add it to the screen's `states` in the screen list. The harness needs Postgres 16's `initdb` and `pg_ctl` first on PATH.
- `projections/<repo>/<id>/`: `projections init <id> --extractor <built-in>` (`projections explore --list` names the ones that fit), or a custom extractor; copy `projections/carehub/screens/` for a screen graph over the repo's screen list.
- README: a Screens graph (from the repo's screen list; `readme-screens.py` reads CareHub's `screen-flow.yaml` shape), an Architecture graph and a Data flow graph, each checked by rendering it once.
- Flutter: ui-diff's golden-test mode (`--snapshots`) gives the same atlas from goldens.

## Never

- ASCII drawings, Markdown tables or code blocks passed off as the visual.
- Pre-build mocks, diagrams or grills.
- Blocking `Stop` hooks from any of these tools (impeccable's installer offers one: this pack copies its skill only).
