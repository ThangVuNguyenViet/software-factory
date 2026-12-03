# Incremental UI diff graph: alternatives, state of the art, verdict

Date 2026-12-03. Task task_32119b4b95b9. Research only: nothing was installed in the owner's setup.
Scratch work: `~/tmp/ui-diff-graph`. Stars, versions and dates are from the GitHub, npm and pub.dev APIs on 2026-12-03.

Evidence tags: **read** = read in the product's docs, README or registry page; **tried** = I ran it; **meta** = registry metadata only (not read in depth).
I looked at no picture of our own graphs or review pages. Third-party tools are judged from docs and receipts.

## 0. Short answers to the owner's four questions

1. **Alternatives to UIGraph.** For the UI diff graph none is a drop-in. The pieces exist separately (section 1). The closest published idea to ours is **Chromatic TurboSnap**: use the dependency graph to find affected stories, re-shoot only those, reuse the baseline for the rest (read). That is our `affected-screens.mjs` plus baseline reuse, done at story level.
2. **Better skills/tools than ours.** No single better set. Our shape (journey map + affected-by-diff + per-screen Playwright baselines + promote on Merge) matches what the best tools do. What we missed: (a) a *generated* route list to check the hand-written map, (b) a state list per screen, (c) a hosted diff UI if we ever want one (Argos or Chromatic), and (d) we never surveyed this field before building. Section 4.
3. **Flutter "cartographer".** A small pub.dev CLI, `cartographer` 0.3.0 by imkiptoo (MIT), that statically reads a Flutter project and draws its navigation graph as a sitemap. It maps routes only. No screenshots, no baselines. It handles `Navigator.push*` and `go_router`. **It does not support `auto_route` or typed go_router routes (its own README, "What it doesn't (yet)"), and zenrouter is not mentioned.** 0 stars, 71 downloads/30 days, published 2026-05 to 2026-10. The mature Flutter pieces are goldens (Alchemist, `flutter_test`) and Widgetbook. See 1c.
4. **Did we look for the state of the art?** Not before this. The earlier design doc (`ui-baseline-and-screen-map.md`) read five peer *skills* and did not survey web visual-testing frameworks. This document is that survey.

**UIGraph, judged for what it is (owner correction 2026-12-03): a system and workflow map and diff, not a UI tool.** Its README (read) describes a persistent map of services, API specs, DB schemas, diagrams and docs as files under `.uigraph/` plus `.uigraph.yaml`, viewed locally. `uigraph lens` reviews a PR from code. The UI side is ours (Playwright baselines, `journeys.json`, the Archify journey graph), so the lack of screenshots is not held against it. Section 5 compares Lens with an Archify before/after on the same change.

## 1. Alternatives

### 1a. Web: screen/journey map and incremental diff

| Tool | Maps screens/journeys? | Diff-only for a PR? | Baselines | Cost | CI/local | Fit (Astro/React) | Maintenance / lock-in | Agent-friendly | Evidence |
|---|---|---|---|---|---|---|---|---|---|
| **Playwright `toHaveScreenshot`** (ours) | No (we add `journeys.json`) | Only what we select. `--only-changed` filters changed *test files*, not app-source changes | Files in repo (`snapshotPathTemplate`), `--update-snapshots` | Free; no tokens | Both | Any | 101.6k★, Apache-2.0, 1.65.2; files in repo | Yes: plain CLI, Test Agents (planner/generator/healer) | read |
| **Chromatic** (Storybook) | Storybook is the component map, not a journey map | **Yes, TurboSnap**: git history + dependency graph, new snapshots only for affected stories, baseline reuse for the rest | SaaS, per branch/ancestry | Free 5,000 billed snapshots/mo (= 25k TurboSnaps); paid above | CI | Needs stories | Made by Storybook team; SaaS lock-in, stories are files | MCP server (beta), skills repo (`chromaui/chromatic-skills`, ~12 skills 2.7-6.4 KB, 2★) | read |
| **Argos** | No | Build compares to a baseline chosen by branch, merge-base and build name | SaaS (MIT client) | Hobby $0, 5,000 screenshots; per-screenshot rates above | CI | Playwright, Storybook, Vitest, Cypress, others | 672★, MIT, `@argos-ci/cli` 7.1.0, 160k/wk, pushed 2026-12-02 | MCP, skills (`argos-cli` 18 KB, `argos-pr-review` 6 KB, `argos-upload` 12.6 KB); `build get <ref> --json` | read |
| **Percy** (BrowserStack) | No | Snapshot diff vs baseline per branch | SaaS | Pricing page empty to my fetch | CI | Any | CLI 86★ | none found | meta |
| **Applitools** | No (has "root cause analysis") | Visual AI compares per test | SaaS | Starter $667/mo annual | CI | Playwright, Storybook | Closed | MCP server mentioned | read (pricing page) |
| **Meticulous** | **Yes, session-derived workflows** | **Yes**: comments on each PR with the impact on workflows; AI picks sessions covering changed code | SaaS, closed | not found | CI | Any web app (script tag) | cli 3.15, 30★ | Agent-generated sessions | read (homepage only; doc paths errored) |
| **Lost Pixel** | No | No | Files or cloud | Free | CI | Any | **Archived**; npm last 2024-11 | n/a | meta |
| **reg-suit** | No | Diff vs expected image on a branch's merge base | S3 / GCS plugin | Free | CI | Any | 1.3k★, npm last 2025-08 | n/a | read (README) |
| **Loki** | No | No | Files | Free | Storybook only, Docker Chrome | Storybook | npm last 2024-08 | n/a | read |
| **BackstopJS** | No (URL scenarios) | `--filter` selects scenarios | Files | Free | Docker rendering | Any | 7.2k★, npm last 2024-09 | n/a | read |
| **Cypress**, **Replay.io** | Traces/replays, no map | No | Replay: SaaS | n/a | n/a | n/a | Replay CLI npm last 2024-07 | n/a | meta |
| **Astro `astro:routes:resolved`** | **Yes: the real route list** | n/a | n/a | Free, no tokens | Build | Astro | Documented integration hook | Yes: JSON | read + **tried** (section 3) |
| **dependency-cruiser** | Module graph; has `--affected <git rev>` ("modules and their transitive dependents since a git revision"), `--reaches`, `--focus`, mermaid output | **Yes (code level)** | n/a | Free | Both | JS/TS; `.astro` support not confirmed | 7.5k★, pushed 2026-12-03 | Yes: JSON/mermaid | read (CLI doc) |
| **madge** | Module graph | No | n/a | Free | Both | JS/TS | 10.2k★, npm last 2024-08 | n/a | meta |
| **Mermaid in PRs** | Draws, does not compute | No | Text in repo | Free | GitHub renders it | Any | 91k★ | Yes | read (GitHub docs) |
| **CodeRabbit** | Per-PR sequence diagrams and ERDs "where they add value" (Change Stack, changelog) | Yes, but from code | n/a | Pro+ plan | PR bot | Any | SaaS | n/a | read (docs, changelog) |
| **Graphite** | Docs page 404'd in my fetch | - | - | - | - | - | - | - | not verified |
| **UIGraph** | System/workflow map (not a UI tool; see section 5) | Lens reviews one PR from code | `.uigraph/` files | Lens: ~508k tokens, $0.93 on a 45-line PR | Local | Any | 88★, 11 downloads/wk | Skill + Lens | read + tried |

No tool I found does all of: saved screen/journey map, diff-selected, before/after capture, pass/fail. Meticulous comes closest as a closed SaaS; Chromatic does it for components.

### 1b. Skills and MCPs for the same job (skills.sh search and GitHub trees, 2026-12-03)

| Name | What it does | Size / installs | Verdict |
|---|---|---|---|
| `software-mansion/argent` (`argent-screenshot-diff`, `argent-qa-flows`, `argent-create-flow`) | Apache-2.0 MCP for iOS/Android simulators, 3,288★, pushed 2026-12-03. Screenshot diff skill is 2,445 B | 32,827 installs for screenshot-diff | The one mobile skill set worth a look for Flutter; not read in depth |
| `argos-ci/argos-javascript` skills | Drive Argos builds from the CLI | 6-18 KB each | Only if we adopt Argos |
| `chromaui/chromatic-skills` | Chromatic workflows | 2.7-6.4 KB each, 2★ | Only if we adopt Chromatic |
| `storybookjs/skills` (`storybook-setup`) | Set up Storybook | 1,793 installs | Setup only |
| `statelyai/skills` | XState v5/v6, `model-based-testing` (12.7 KB), `build-machine`, `verify-in-place`, `loop-to-machine` (47 KB) | 97★, MIT, pushed 2026-12-01; installs 25-629 | Relevant to section 6 |
| `cathrynlavery/diagram-design`, `softaworks/agent-toolkit/c4-architecture`, `spillwavesolutions/design-doc-mermaid` | Diagram generation | 4k-115k installs | Same job as our Archify; no diff logic |
| `archify.si/archify-pr` (6,435 installs) | Archify per PR | 1.6 KB | Already have the Archify delta module (`delta/architecture-delta.mjs`, a canonical comparator of two architecture models) |
| `mono0926/skills/flutter-golden-test`, `zakariaf/flutter-skills/widget-golden-and-a11y-testing` | Flutter golden tests | 20 / 302 installs | Low adoption |
| `cartographer` skills | Unrelated (knowledge mapping) | - | Not the Flutter tool |

Nothing found maintains a screen map and selects by diff. Token cost per skill is not stated anywhere I read; SKILL.md sizes above are the only hint (about 600-4,500 tokens each when loaded).

### 1c. Flutter

| Tool | What it is | Evidence |
|---|---|---|
| **`flutter_test` goldens** | `matchesGoldenFile`, baselines in repo | known; not re-read |
| **Alchemist** 0.15.0 (Betterment) | Golden tests; published 2026-11-17, 374k downloads/30d, 228 likes | meta |
| **golden_toolkit** | **Discontinued** on pub.dev, last 2023-02 | meta |
| **golden_screenshot** 12.2.0 | Store screenshots from goldens | meta |
| **Widgetbook** 3.25.0 | Sandbox for widgets and screens; 611k downloads/30d; generator package; **Widgetbook Cloud** adds snapshot review ("Detect all UI changes"): Free 1,000 snapshots/mo, Starter $149 (10,000) | read (pricing, docs) |
| **Patrol** 4.12.0 (LeanCode) | E2E with native interactions; has an MCP | read (docs) |
| **Maestro** | YAML flows, Apache-2.0, 16.6k★; Studio, CLI, Cloud | read (docs home) |
| **cartographer** 0.3.0 | Static nav graph CLI, `--output map.json` for CI. **Not a dev_dependency** (analyzer ^13 / meta ^1.18 conflict), install with `dart pub global activate`. No `auto_route`, no typed go_router. 0★ | read (README) |
| **dartograph** 0.17.0 | Dependency graph analysis for Dart, 1,004 downloads | meta |
| **zenrouter** 3.0.0 | Typed route graph with `RouteManifest`; its own `zenrouter_devtools` has a Graph tab | read (README) |

For a zenrouter app, cartographer is the wrong tool. The route list comes from `RouteManifest`, which is already typed code. A script that reads the manifest is cheaper than a generic analyzer.

## 2. What the web equivalent of "goldens + cartographer" is

- Goldens = Playwright `toHaveScreenshot` baselines in repo. We have this.
- Cartographer = a generated route/screen list. On Astro that is the `astro:routes:resolved` hook (tried), on a Next app it is the route manifest, on any JS app dependency-cruiser's graph from the page entry points.
- Widgetbook/Storybook = component and state sandbox. Optional for us.

## 3. Trial (one, zero model tokens)

**Question:** can a generated route list check our hand-written `docs/ui/journeys.json` on baron? **Tried:** a throwaway Astro integration subscribing to `astro:routes:resolved`, loaded through a temporary config in the baron worktree (removed afterwards; `git status` clean; nothing installed). `astro build` exit 0, 5 s.

Result: **78 routes: 26 pages (22 prerendered, 4 server), 5 endpoints, 47 redirects.** Our map has **8 screens**. So the generated list found 18 or more page routes with no screen entry. That is a real finding and it came for free. (Dynamic routes expand to patterns like `/beers/[id].json`; some of the 26 are legacy pages that may not need a baseline. A human decides which, but the check should force that decision.)

Cost: 0 model tokens. About 12 tool calls and 4 s of build.
Not tried: dependency-cruiser on `.astro` files (needs a download; support unconfirmed), Argos, Chromatic, Meticulous (all need an account or SaaS spend).

## 4. Verdict

**Is our setup a good shape?** Yes. Hand-written journey map, affected-by-diff selection, Playwright baselines in the repo, promote on Merge, scoped runs. This is the file-based, no-SaaS version of what TurboSnap and Meticulous do. Nothing found beats it for cost: no tokens in the loop, no per-screenshot fee, no lock-in.

**What we got right**
- Baselines as files in the repo (Argos, Chromatic and Widgetbook Cloud each need a SaaS account and bill per snapshot).
- Select by diff (same idea as TurboSnap and `dependency-cruiser --affected`).
- Promote the baseline on Merge, not on every push (matches Argos's baseline-by-merge-base idea).
- Deterministic scripts for selection, so no model call per PR (UIGraph Lens spent about 508k tokens, $0.93, on a 45-line PR; our Archify before/after of the same change costs 0 tokens to compute).

**What we missed**
1. A **generated** list to check the hand-written map. Trial 3 shows 8 vs 26 pages on baron.
2. **State lists** per screen (empty, loading, error, filled). The map names screens, not states. Section 6.
3. A **hosted diff viewer**. Files in a repo are not a review surface; Argos or Chromatic give accept/reject UI. Not needed while the owner reviews our own review page.
4. We never ran this survey before designing.
5. `affected-screens.mjs` uses path globs plus import closure. dependency-cruiser's `--affected` does the same closure with a maintained tool; compare before extending ours.

**Change list, cheapest first**
1. Add a `routes:check` step to the baron map script: read `astro:routes:resolved` output, fail when a page route is in neither `screens` nor an `ignore` list in `journeys.json`. About 40 lines, no tokens. Same shape for a Next app (route manifest) and zenrouter (`RouteManifest`).
2. Add a `states` list per screen to `journeys.json` and shoot one baseline per state (section 6).
3. Try `dependency-cruiser --affected` against `affected-screens.mjs` on one repo; keep ours if equal.
4. Only if the owner wants a hosted accept/reject UI: Argos (MIT client, Playwright integration, $0 up to 5,000 screenshots).
5. Skip for now: Chromatic/Storybook (needs stories we do not have), Meticulous (closed, price unknown), Lens (about 508k tokens, $0.93, 45-line PR; a system/workflow tool, see section 5), cartographer (no auto_route/zenrouter).

## 5. Section E: backend and system design

**Is UIGraph the backend equivalent of the UI journey graph?** Partly. Its persistent map (read, README): services, datastores and dependencies in `.uigraph.yaml`; diagrams, API specs, DB schemas, saved queries and docs under `.uigraph/`; "the viewer reads the files on every page load"; the agent writes them through `/uigraph <request>`, and `.uigraph/AGENTS.md` tells agents to update diagrams after a change. So it is a saved map of files kept current **by an agent asked to update it**, not by a script that detects drift. Lens reads the artifacts near a change into its prompt (`dist/agents.mjs`: "read the ones near this change") and writes a review; it does not compute an "only what this PR touches" graph on the saved map.

### 5.1 Same change, two ways: baron PR 152 (+45 -25, 8 files)

**(a) Lens, re-run once** (`--agent claude --model sonnet`, from my copy of the package patched in scratch only to log `result.usage`; nothing else changed). Models in the usage data: `claude-sonnet-5-5` plus `claude-haiku-5-5`. baron has no `.uigraph.yaml`, so Lens built the "before" side from the base checkout itself.

| Step (10 agent calls, 9 stages plus 1 retry; they ran partly in parallel) | Turns | Input | Output | Cache write | Cache read | Total | $ |
|---|---|---|---|---|---|---|---|
| 1 | 2 | 4 | 1,991 | 17,740 | 15,774 | 35,509 | 0.094 |
| 2 | 2 | 4 | 924 | 15,284 | 14,687 | 30,899 | 0.073 |
| 3 | 4 | 8 | 1,270 | 17,271 | 47,560 | 66,109 | 0.088 |
| 4 | 2 | 4 | 1,835 | 19,672 | 17,989 | 39,500 | 0.100 |
| 5 | 4 | 8 | 1,446 | 18,181 | 48,391 | 68,026 | 0.093 |
| 6 | 3 | 6 | 1,665 | 18,463 | 32,802 | 52,936 | 0.095 |
| 7 | 3 | 6 | 3,403 | 26,932 | 48,910 | 79,251 | 0.148 |
| 8 | 3 | 6 | 968 | 20,816 | 38,432 | 60,222 | 0.098 |
| 9 | 3 | 6 | 508 | 15,178 | 27,869 | 43,561 | 0.070 |
| 10 | 2 | 4 | 323 | 16,088 | 15,940 | 32,355 | 0.071 |
| **Total** | | **56** | **14,333** | **185,625** | **308,354** | **508,368** | **$0.93** |

Read it as: only 14k tokens are output; 97% of the total is cached context (cache write plus read) re-read by each step. The first trial's 494,908 and this run's 508,368 agree within 3%. The run took about 1 min 50 s and left a 45 MB `~/.uigraph` (deleted, see the end of this section).

What Lens produced for the change (read from its run file, no pictures):
- **Flow, before/after:** one flow, "What happens to a Beer with no online price", 3 steps each side: `Price list` ("filter drops it" then "onlinePrice: null"), `forPriceList` ("only priced rows" then "unavailable: true"), `Online menu` ("Beer not shown" then "grayed, no price"), each step anchored to file and line range on the base or head side. `branches` is empty.
- **Decisions:** 4 (which Beers get no price; server treats null as unknown; grayed display with no status text; unavailable Beers left out of recommendation rows), each tagged `asked` or `author` and anchored to lines.
- **Per-behaviour test table:** 5 behaviours: 3 covered with named tests, 2 untested (menu rendering of an unavailable Beer; `closeBeers`/`pairRow` filtering with `beerOff`).
- **Also:** scope (c1-c3 built), rollout steps and checks (deploy as one PR; check at 390 px; try an order for beer-102), one low finding (no test for the grayed behaviour), verdict "no blocking problem", confidence 4/5.

**(b) Archify before/after I authored** from the diff (`docs/research/ui-diff-graph-pr152/base.json`, `head.json`, `compare.receipt.json`; the 2.3 MB `compare.html` is not committed). Eight components, seven connections: content, `buildPriceList`, `load.ts`, `forPriceList`, `menu.js`, Diner, `onlineCatalogue`, `POST /api/online-orders`. `archify validate` passed on both; `archify compare architecture base head` returned a complete receipt: **4 components changed (buildPriceList, forPriceList, menu.js, onlineCatalogue), 2 connections changed (row counts 88 to 90 on the two edges), 0 added or removed.** The comparison is deterministic and costs 0 model tokens; my own tokens were reading the diff and writing two 2.5 KB JSON files, about 20-30k tokens by estimate (I cannot read my counter; dollar cost not readable).

**Judged on content** (I checked each claim against `gh pr diff 152` and `git grep` on main, not by looking at a picture):

| Question | Lens | Archify (mine) |
|---|---|---|
| Touched services and calls | Right, but one linear chain of 3 steps. The server path (`onlineCatalogue`, `/api/online-orders`) is not in the flow, only in decisions and tests | Right: both readers of the price list (menu path and server path) are drawn, with the 4 changed nodes marked. `load.ts` shown as a pass-through, as it is |
| Data | Names `onlinePrice: null` and `unavailable: true` | Shows only the row counts (88 to 90); misses the new `unavailable` field in `OrderProduct` (`order/catalog.ts`) |
| States | Gets the key one: unavailable is grayed with no text, distinct from sold out | Not drawn (`compare` supports architecture only; a lifecycle diagram has no compare) |
| Decisions, tests, risks | Yes: decisions, 3 of 5 behaviours covered, 2 untested, rollout checks | None; that is not what the diagram is for |
| Missed by both | The `GLOSSARY.md` change and the `plans/reports` screenshot (not system behaviour) | |
| Cost | 508,368 tokens, $0.93, 1 min 50 s | 0 tokens for the diff; about 20-30k to author |
| Reproducible | A model re-reads the code each run | The same two files give the same receipt every time |

**Can Lens's flow replace or feed our review-artifact system graph?** It cannot replace it: its flow is a 3-step chain and misses the server branch, and it costs about 20 times the authoring tokens of the Archify pair. It can **feed** it: the flow is already structured (`before.steps`, `after.steps`, a `changed` flag, a file and line location per step), which maps one-to-one to nodes in an Archify base/head pair, and the `tests` table (covered or untested per behaviour) and `decisions` list are the two things our review page lacks. Cheapest use: take those two sections, keep our graph authored by the reviewer that already reads the code.

**What the persistent UIGraph map adds as the "before" side.** In this run there was no map, so "before" was rebuilt from the base checkout (one of the ten calls). A saved map (`.uigraph/` diagrams and `.uigraph.yaml` dependencies) would give a fixed, reviewed "before" and let Lens name services it cannot see in one repo (its own rollout check said "I cannot see other services"). The limit: it stays current only when an agent is asked to update it; nothing detects a stale map. That is the same gap our `journeys.json` has, which the route check in section 4 closes for UI.

**Cleanup done after the run.** `uigraph stop` stopped the viewer (pid 22325); nothing listens on port 8447 (checked with `lsof`); `~/.uigraph`, `~/tmp/ui-diff-graph/uig-run` (a 1.6 GB scratch copy of the npx cache) and `/tmp/lens-usage.jsonl` are deleted. Final viewer state: stopped, no process, no port.

| Tool | Gives | Per-PR "what changed" | Cost / fit | Evidence |
|---|---|---|---|---|
| **UIGraph** | Map files + viewer + Lens | No computed graph on the map; Lens writes a flow and test table per PR | 88★, Lens ~508k tokens, $0.93/PR | read + tried |
| **Archify** (ours) | Diagrams; `delta/architecture-delta.mjs` compares two architecture models canonically | **Yes, a delta between two model files** | Free; deterministic | read (code header) |
| **Structurizr** (C4, 589★, Apache-2.0) / **LikeC4** (6.3k★, MIT, `likec4` 1.61.1, 315k/wk) | C4 model as code | Diff the model file; no per-PR view built in | Free | meta |
| **Mermaid in repo** | Text diagrams GitHub renders | Text diff only | Free | read |
| **oasdiff** (1.5k★, Apache-2.0) / **openapi-changes** | OpenAPI diff, breaking changes | **Yes, the exact changed endpoints** | Free; Optic is archived | meta |
| **Atlas** (8.9k★) | Schema as code, migration lint, inspect/diff | **Yes, the changed tables** | Free CLI; v1.4 ships agent skills | read (lint page) |
| **SchemaSpy** | DB docs and ERDs | No (LGPL, last push 2026-03) | Free | meta |
| **dependency-cruiser** | Module graph, `--affected`, `--reaches`, mermaid | **Yes, changed modules and dependents** | Free | read |
| **Nx graph / `nx affected`** | Project graph, tasks affected by a PR | **Yes, affected projects** | Free (Nx Cloud CI in private beta) | read |
| **Moon** (4.2k★) | `moon query projects --affected` | **Yes, affected projects as JSON** | Free | read |
| **CodeRabbit** | PR sequence diagrams and ERDs from code | Per-PR, text from a model | Pro+ | read |

**Is a per-PR "affected services, APIs and tables" graph worth building?** Yes, and it is cheaper than the UI one because every piece is deterministic and already exists:
- affected services = Nx or Moon affected projects, or dependency-cruiser `--affected` for a TypeScript monorepo;
- affected APIs = oasdiff between base and head OpenAPI;
- affected tables = Atlas schema diff, or the migration files in the diff.

**Can it reuse the UI machinery?** Yes: a map file (services/APIs/tables, the same shape as `journeys.json`), an affected-by-diff script (the same glob + import closure idea), and `coverage.mjs` hunk accounting to show every hunk landed in a node. The new part is only the three diff adapters above. Render with Archify or Mermaid; no model call is needed to *compute* the graph.

**Best fit.**
- **hackathon (CareHub, TypeScript services):** `dependency-cruiser --affected` or Nx/Moon affected (whichever the repo already uses) for services, oasdiff for APIs if specs exist, migration-file diff for tables. Archify delta to draw it. I did not run any of these on hackathon.
- **nestle-vn:** not inspected in this task. The same adapters apply to whatever its stack is; check its stack first.
- UIGraph is a fair candidate for the saved system map; do not run Lens per PR (about 508k tokens), take its test-coverage table and decisions list as plain sections instead (5.1).

No backend trial was run (docs only, 0 tokens).

## 6. Section D2: statecharts and model-based UI testing

**What it is today (read, stately.ai docs).**
- **XState** 5.33.4 (30.6k★, 8M downloads/week). In v5 the graph utilities ship inside the package: `import { getShortestPaths, getSimplePaths } from 'xstate/graph'`. The docs list their uses: generate test cases covering reachable states and transitions, visualize, validate reachability, document user flows.
- **`@xstate/test`**: the old 0.5.1 (`createModel`, `withEvents`, `testCoverage()`) is **deprecated**, "superseded by @xstate/test@2" for XState **v6 (beta)**. The v6 guide has `testPaths(model, sut)`, a `cover: { requirements }` option, an `assertTestCoverage` helper, and **`createPlaywrightSut()`** to connect handlers to a Playwright page. It needs `xstate@beta` and `fast-check`. So the live path for new work is a beta.
- **Stately Studio** (editor, simulation, export to TS): Free $0 with public projects and 200 AI credits/mo; Pro from about $33/mo.
- **Stately skills** (`statelyai/skills`, MIT): `model-based-testing` says to replace e2e tests only after a parity check passes, and to report only runs that happened.

**Does a project have to be refactored?** No. The v6 guide says the **model sits next to the code**: you write a machine for the flow, then an adapter ("SUT") that maps each event to a UI action (click, fill) and reads state back through a `projectModel`/`read()`. The docs name the real costs: "Writing and maintaining the model is the main upfront cost", reset the app between runs, control unstable dependencies, and generated paths can lengthen CI, so run most paths against a fast API or component and few through the browser. The app does not need to be written with XState.

**What it gives us that the baseline work lacks.**
- A per-screen **state list** (the states and events of the machine) to put in `journeys.json`, with one baseline per state.
- A real **state and transition coverage number** (every state reached, every transition taken), which `coverage.mjs`'s hunk accounting cannot give. Hunk accounting says "this changed line is covered by a screen"; model coverage says "this flow's states and transitions were all exercised".
- Per-PR: the diff touches a machine file, so the affected states and transitions are the changed nodes of that machine. This is the same selection idea as the screen map but at a finer level.

**Versus our `/statechart` skill.** `/statechart` model-checks a TLA+ spec and draws the result as Mermaid; it finds rule-breaking states from a spec, not from the running UI. XState model-based testing drives the real app along generated paths. They answer different questions: `/statechart` proves the design cannot break a rule; XState MBT proves the built UI follows the model. For a flow where a wrong order costs money (checkout, pairing), the cheap order is a machine in code, with `/statechart` kept for the cases where an invariant needs checking.

**Matt Pocock.** He has XState repos (`xstate-catalogue`, `xstate-codegen`, `xstate-next-boilerplate`; GitHub search). I did not find a statement of what he recommends today, so I make no claim.

**Flutter/Dart side (meta + our rules).**
- XState has **no real Dart port** (`xstate` on pub.dev is a 0.0.1 WIP from 2020). Dart state-machine packages exist: `state_machine` 3.0.3 (Workiva), `statemachine` 3.4.0, `fsm2` 3.4.1 (UML-style). `bloc_test` (1.45M downloads/30d) tests blocs, which are state machines in practice.
- Our Flutter rule: presentation state lives in `BeaconController` ViewModels using `state_beacon` (beacons, async beacons instead of loading flags). A separate FSM library would **clash with that rule** or duplicate it. The fit is a **sealed class** for the screen state in the ViewModel (the AGENTS.md Dart rules already prefer sealed types and pattern matching), with the transitions as ViewModel methods. That is a state machine without a library, and a per-state golden (Alchemist) plus a `bloc_test`-style transition test gives the same coverage idea.
- So for Flutter: a state list per screen in `journeys.json` + one golden per state is the cheap win; skip a model-based library.

**Recommendation.** Do not adopt XState MBT now: v6 is beta, and the upfront modeling cost is real. Take the cheap half instead: a `states` list per screen in `journeys.json`, one baseline per state, and a coverage number computed as states-with-a-baseline over states-listed. Revisit `@xstate/test@2` when v6 is stable, for the two or three flows where order matters. No trial was run (docs only).

## 7. Token use per step (estimates; I cannot read my own counter)

| Step | Estimate |
|---|---|
| Tool metadata and registry sweeps (GitHub, npm, pub.dev) | about 25k |
| Docs reads: Chromatic, Argos, Storybook, Playwright, Meticulous, Widgetbook, Maestro, Patrol | about 45k |
| skills.sh sweeps and skill trees | about 15k |
| Cartographer README and zenrouter | about 8k |
| Trial (Astro route dump, 3 tool calls plus a retry) | about 10k |
| D2 (XState, Stately docs) | about 20k |
| E (backend tools) | about 20k |
| Section 5.1: Lens re-run (measured in its usage data) | 508,368 tokens, $0.93, paid by the owner's Claude login |
| Section 5.1: reading the Lens run file, the diff, and authoring the Archify pair | about 35k |
| Writing this file | about 15k |
| **Total** | **about 190k of my own tokens, under the 200k cap, plus the Lens re-run's 508k measured tokens ($0.93)** (no SaaS signup) |

## Sources
- Chromatic TurboSnap https://www.chromatic.com/docs/turbosnap/ ; pricing https://www.chromatic.com/pricing
- Argos pricing https://argos-ci.com/pricing ; skills in https://github.com/argos-ci/argos-javascript
- Storybook visual tests https://storybook.js.org/docs/writing-tests/visual-testing
- Meticulous https://app.meticulous.ai (homepage)
- Applitools pricing https://applitools.com/platform-pricing/
- Widgetbook pricing https://www.widgetbook.io/pricing ; docs https://docs.widgetbook.io/
- Patrol https://patrol.leancode.co/ ; Maestro https://docs.maestro.dev/
- cartographer https://pub.dev/packages/cartographer , https://github.com/imkiptoo/cartographer
- zenrouter https://github.com/definev/zenrouter
- Astro hook https://docs.astro.build/en/reference/integrations-reference/ (`astro:routes:resolved`)
- dependency-cruiser CLI doc https://github.com/sverweij/dependency-cruiser/blob/main/doc/cli.md
- XState graph https://stately.ai/docs/graph ; model-based testing https://stately.ai/docs/model-based-testing ; legacy `@xstate/test` https://stately.ai/docs/xstate-test ; pricing https://stately.ai/pricing ; skills https://github.com/statelyai/skills
- Nx affected https://nx.dev/docs/features/ci-features/affected ; Moon https://moonrepo.dev/docs/commands/query/projects
- Atlas lint https://atlasgo.io/versioned/lint ; oasdiff https://github.com/oasdiff/oasdiff
- CodeRabbit https://docs.coderabbit.ai/ and its changelog (Change Stack)
- GitHub Mermaid https://docs.github.com/en/get-started/writing-on-github/working-with-advanced-formatting/creating-diagrams
- UIGraph README and package (tried earlier, PR #450)
