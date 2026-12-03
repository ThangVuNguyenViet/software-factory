# Saved UI baseline and screen map (design, 2026-12-03, item 122)

**Problem.** Every PR recaptures base and head screenshots, and nothing in the repo says what the approved UI looks like or how screens connect. The UI review starts from zero each time.
**Goal.** Keep an approved screen map and approved screenshots in the repo. A PR re-shoots only the screens its diff touches and is compared with the last approved image. Merge promotes the new images. The review page reuses both.

## Peers (read, not installed)

| Peer | What it does | Take / leave |
| --- | --- | --- |
| Playwright `toHaveScreenshot` ([docs](https://playwright.dev/docs/test-snapshots)) | The standard web tool. Compares to a stored PNG next to the test, `--update-snapshots` rewrites it, `snapshotPathTemplate` sets the path, `maxDiffPixelRatio` the tolerance. `--only-changed=<ref>` runs only test **files** that changed, which does not follow app-source changes. | **Take** it as the web comparer. **Leave** `--only-changed`; our diff-to-screen map does that job. |
| `patricio0312rev/visual-regression-tester` | Playwright config, `threshold`, a CI step that uploads `*-diff.png`, a `test:visual:update` script. Plain recipe. | **Take** the config and the rule "update baselines only on purpose". **Leave** Chromatic. |
| `affaan-m/ecc` `browser-qa` | Three widths (375, 768, 1440), compare against **committed** baselines, and "no baseline means INCONCLUSIVE, never a silent PASS". | **Take** the no-baseline rule and the width set. |
| `design.how` `ui-review` | Scope is "the branch's changed screens, else the five top routes". Findings must cite a capture and a width. Ends with a `Coverage:` line. | **Take** changed-screens scope and the `Coverage:` line. Our `review/ui-review-brief.md` already covers the criteria. |
| `richhemsley3` `screen-flow-diagram` | A screen flow as data: `screens[{id,name,type,exits[{action,target}]}]`, drawn as wireframes with D3. | **Take** the data shape (screen, exits with an action label). **Leave** the wireframes: we draw with Archify and show real screenshots. |
| `playwright-visual-testing` (manutej) | A 1,900-line Playwright MCP tool reference. Nothing on storing baselines. | Nothing to take. |

For Flutter the standard is `flutter_test` golden files: `matchesGoldenFile('baseline/x.png')` and `flutter test --update-goldens`. Goldens differ between macOS and Linux fonts, so generate and compare on one platform (or use `alchemist`, which separates CI goldens from platform ones).

## Layout in the repo

```
docs/ui/journeys.json                  the screen map: one source of truth
docs/ui/journeys.html                  Archify graph, built from journeys.json (never edited by hand)
docs/ui/baseline/<screen>/<state>-<viewport>.png     approved images, e.g. orders/default-1440.png, orders/empty-390.png
docs/ui/baseline/manifest.json         per image: sha256, base commit it was approved at, PR number
```

`journeys.json` (shape taken from screen-flow-diagram, keyed to code so a diff can be mapped):

```json
{ "viewports": {"1440": [1440, 900], "390": [390, 844]},
  "screens": [{ "id": "orders", "route": "/order", "entry": "src/pages/order.astro", "files": ["content/online/**"], "runtime": ["src/lib/online-order/**"],
                "states": ["default", "empty"], "sample": null, "shot": "tests/ui/orders.spec.ts" }],
  "journeys": [{ "id": "place-order", "steps": ["menu", "orders", "checkout"] }],
  "edges": [{ "from": "menu", "to": "orders", "action": "Order online" }],
  "shared": ["src/components/**", "src/styles/**"] }
```

The journey flow graph from `/research-and-product-design` (step 2) is this file drawn. That step now **writes** `journeys.json` instead of a one-off Archify spec, and Archify renders `journeys.html` from it. A new design round edits the same file.

Each screen says how a diff reaches it, in three ways: `entry` (the page file; its import closure is followed), `files` (data the page reads that no import shows, such as `content/**`), and `runtime` (code the page only calls at run time, such as a server module behind an API route). `states` lists every state that gets a baseline image; a state the spec cannot reach does not appear. A screen with a dynamic route (`/beers/[slug]`) names a `sample` route that is shot (`/beers/<slug>`); with none, it has no spec.

For Flutter, `route` is the go_router/zenrouter path or the widget name, `files` are `lib/features/<screen>/**`, and `shot` is the golden test file.

## Diff to affected screens (plain code, no model)

1. `git diff --name-only <merge-base>..HEAD`.
2. A file in the import closure of a screen's `entry`, or matching its `files` or `runtime` globs, marks that screen. (Built in baron: `scripts/ui/affected-screens.mjs`. In the first trial a server module the Order screen calls only through its API was reported as reaching no screen, which is why `runtime` exists.) A config or lockfile change (`everything`) marks every screen. A file under `shared` marks every screen that imports it, found with the import graph (baron's script follows `from`/`import` lines; `design/imports-ts.mjs` is the alternative). A changed `src` file that no screen reaches is listed as unmapped in the report and marks nothing.
3. Marked screens, plus the neighbours one edge away when the diff changes `edges`, are the **affected set**. A diff that touches no UI glob (`ship.json` `ui.globs`) has an empty set and skips UI capture.
4. The affected set is printed in the report as `Coverage: screens X, Y of N, widths 1440 and 390`.

## Compare a PR with the baseline

- **Web:** one Playwright spec per screen (`shot`), run as `playwright test --grep @<screen>` for each affected screen only. `await expect(page).toHaveScreenshot('<state>-<viewport>.png')`, with `snapshotPathTemplate` pointed at `docs/ui/baseline/{arg}`. Fixed fonts, `animations: 'disabled'`, a fixed clock and seeded data. **The baseline is made by the same command as the check**: the same spec, config, server and flags, with web fonts blocked (the page renders in the fallback fonts) and the dev server's overlay or toolbar removed. In baron's first run the Astro dev toolbar was in the first baseline and would have hidden real drift. A baseline made another way (a different browser, a screenshot script) is not accepted.
- **Platform.** Baselines are made on macOS only, with the Chromium that Playwright installs. Rendering differs on Linux, so a Linux or CI run is a later step: a second set under `docs/ui/baseline/linux/` or a pinned container image, decided when the first CI run exists. Until then the check runs on the Mac only.
- **Flutter:** golden tests per screen, `flutter test <shot> ` for the affected screens only, goldens in `docs/ui/baseline/`.
- Result per image: same, changed, new, or **no baseline (inconclusive, not a pass)**. The changed images go to `pairs/<screen>-<state>-<viewport>-before.png` (copied from baseline, not recaptured) and `-after.png` (the PR's capture), the existing `pairs/` layout.
- The independent UI reviewer reads only the changed pairs and the map edges around them, as today.

## Update the baseline on Merge

On the owner's Merge, a script (plain code, in `ship merge` after the merge checks pass) copies the reviewed `-after` images into `docs/ui/baseline/`, never by running Playwright's `--update-snapshots` (its default rewrites only images that differ beyond the tolerance, so small real changes would be skipped, and it would promote whatever the page renders at that moment rather than what the owner saw). It rewrites `manifest.json` with the merged commit and PR number, and commits that to main as a follow-up. A reviewed image whose bytes no longer match what the owner saw does not promote. A PR that changes a screen but not its baseline stays failing, so a drifted baseline cannot hide. Rebase never triggers a recapture (owner's rule of 2026-11-25): the diff is mapped again, and only an affected screen whose base commit moved is re-shot.

## What the review-artifact skill must change

- Section "For UI changes the reviewer captures before and after": **before comes from `docs/ui/baseline/`, never from a base checkout**. Only the after images are captured, and only for the affected set.
- The screen flow figure is `docs/ui/journeys.html`, with this PR's affected screens highlighted, instead of a redrawn flow.
- The reviewer's report ends with the `Coverage:` line and the verdict for each changed pair. Unchanged screens are not shown.
- No baseline for an affected screen means the PR says so and the first Merge creates it; it is not a pass.

## What the first build showed (baron PR 154, 2026-12-03)

One screen, `/pairing`, at 1440 and 390: map, diff script and spec, proved on a scratch branch (a column narrowed by 60 px: the script named the screen, the 1440 spec failed on 6% of pixels, 390 passed). It led to the five changes above: the `runtime` list, same-command baselines with fonts blocked and the toolbar removed, copy-not-update promotion, macOS-only with a later CI path, and per-screen `states` and a `sample` route. Still open: specs for the other screens and the Merge promotion script.

## Scoped runs (diff-only tests and screens, 2026-12-03)

The per-PR check runs only what the diff can have changed; the full suites stay for CI, the merge-time gate and the owner's full run. In baron: `scripts/test-changed.mjs` (`pnpm test:changed`) runs `vitest related <changed files>` and the Playwright specs of the affected screens only; no affected screen means no browser run. It runs everything, with the reason printed, when a config or lockfile changed, when `content/` data the tests read at run time changed, when a source file was deleted, or when a changed `src/` file maps to no screen.

How the evidence reads when only some tests ran: a step that narrows its run writes `{summary, full, reason}` into `$SHIP_SCOPE_DIR`; `ship gate` keeps it in `gate.json` (`steps[].scope`, `scoped: true`) and the PR's gate line becomes `passed on <sha> (scoped: ran 2 of 36 test files in 0.8 s vs 2.1 s full; ...; the merge-time gate runs everything)`. A scoped pass is never cached, never carried past a main merge and never reused for the same head, so a full gate still runs when the owner merges. The reviewer lists the scoped command and its counts from that line, and the `Coverage:` line comes from the same `affected-screens.mjs`. Measured in baron: the whole unit suite is 2.1 s and the one spec 7.6 s (dev-server start included), so the saving there is about a second; it grows with the suite.

## Lens trial

One run, `npx uigraph@latest lens ThangVuNguyenViet/baron#152 --agent claude --model sonnet` (baron PR 152, +45 -25, 8 files, merged 2026-12-03). Nothing else was installed.

- **Agent and model.** Lens starts no hidden agent. With `--agent` it uses that one, through the Claude Agent SDK with the owner's own Claude login, tools limited to read-only `git grep` / `git show` on a temporary checkout, `settingSources: []`, at most 80 turns per step. With no `--agent` it asks. Here: Claude, model alias `sonnet`.
- **Token use, visible.** It runs 9 separate agent steps and logs each: map 54,307, decisions 30,681, scope 32,468, rollout 48,746, flow 39,087, tests 67,633, story 108,629 (one rejected result retried), findings 82,691, verdict 30,666. **Total 494,908 tokens in about 2 minutes for a 45-line PR.** Cost in dollars is not shown or saved (the run file keeps tokens only), and the total grows with the PR. Every run is saved in `~/.uigraph/lens/runs`, and a rerun of the same head is reused. Its code goes to the model provider.
- **What it showed.** An intent summary checked against the PR description, a before/after flow of the code path, a per-behaviour test coverage table, the decisions the author made, a ship order with checks, and a verdict (no findings, confidence 4/5). It found that the new grayed-out state in `menu.js` has no test, and that one beer stays hidden until it has a photo.
- **What it did not show.** No screenshots and no rendered screen at all (it reads code only), no baseline, no screen map across the app. It does not know the owner's review rules.
- **Does it add to our review page?** Two things the page lacks: the per-behaviour "has a test / untested" table, and a short ship-order with checks. Its flow and verdict repeat what the fresh independent reviewer already writes, for a large token cost. **Verdict: do not adopt it; steal those two ideas as plain sections of the review page.** It does nothing for the baseline problem. Its own `.uigraph/` map is for services and APIs, not screens.
- **Left behind on this Mac.** `~/.uigraph/` (45 MB: a bare clone of baron and the run file). Delete it if not wanted.

## Build first

**The diff-to-screen map plus the baseline compare for one repo, web first.** Build `docs/ui/journeys.json`, a small script that maps `git diff` to screens (the "Diff to affected screens" section, about 80 lines, tested on baron's real PRs 150 to 152), and the Playwright spec for one screen with its first baseline. That alone gives the `Coverage:` line and removes the base-checkout capture. Do the Merge-time promotion and the review-artifact edit after the first real PR has shown that the map's globs are right. Do not build the Flutter side or the Archify rendering of `journeys.json` until one web repo runs.
