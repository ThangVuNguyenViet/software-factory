# AGENTS.md

The owner's skill pack, templates and stack defaults. No orchestrator, daemon or hook lives here: Claude Code Projects runs the work (coordinator plus threads). Attach this repo to every Claude project so its `.claude/skills/` load in every thread, cloud or local; then read the target repo's own AGENTS.md.

## Layout
| Path | What it is |
| --- | --- |
| `.claude/skills/<name>/` | The skills. Upstream ones are pinned copies (`skills.lock`, each folder's `UPSTREAM` file); never edit them, re-sync instead. |
| `launch-skills/<name>/` | The marketing skills. No session loads them by itself; for launch work read `launch-skills/<name>/SKILL.md`. Same pinning as above. |
| `.claude/agents/` | pstack's agents, copied by the same script, and our own `web-fetcher` (Haiku reads web pages and hands back quoted extracts). A session with this repo attached loads them; on the Mac `~/.claude/agents/` links to them. |
| `skills.lock`, `scripts/sync-skills.sh` | Upstream repo, commit and path of each copied skill; the script re-copies them. |
| `projections/<repo>/<id>/` | Projection definitions for each product repo, copied into the checkout's `.github/projections/` for a run and removed after (`--root` outside the product repo does not work). |
| `contracts/<repo>/*.prose.md` | Standing promises about our own work on a product repo, each with what counts as kept and its proof. Say `prose run contracts/carehub/features-used.prose.md`. State goes in the folder the caller names, never in a repo. `scripts/features_changed.py` does the first one's comparing without a model. |
| `ui-diff/<repo>.json` | ui-diff config for each product repo's screenshot atlas (`run.sh --config`). CareHub's runs the main checkout's harness on both worktrees, so an old base still starts. |
| `templates/claude-project-instructions.md` | The text to paste into each claude.ai project's instructions. |
| `templates/cloud-setup.sh` | Cloud environment setup: the tools the skills call (ui-diff's browser kit, projections CLI, taste-skill). |
| `scripts/sdlc-metrics.py` | Token-free spend by stage (plan, research, implement, checks, review, visual, artifact, status) and per merged PR, from Claude Code transcripts (`--transcripts DIR`) and `gh`; never calls a model. Run it where the transcripts live. |
| `templates/` | Also `AGENTS.repo.md`, `justfile`, `.worktreeinclude`, `vm-bootstrap.sh` (a Linux VM for Remote Control threads). |
| `standards/` | Stack defaults (TypeScript, Flutter + Serverpod, deployment). |

History: the custom factory is at the tag `archive/v1-custom-factory`; the Orca era and the custom review scripts at commit `d734ece` and in PR #1020's history.

## Skills
| Skill | Source | Use |
| --- | --- | --- |
| `visual-review` | own | On request only, as are `ui-diff` and `projections`. Post-build review page in one command (`scripts/review.sh`): screen atlas, screen graph, structure diffs, then verdict and fresh reviewer. |
| `ui-diff` | davidamunga/ui-diff | Before/after screenshots, pixel and style diffs of affected routes. |
| `impeccable` | pbakaus/impeccable | Critique and audit of existing app UI (skill only, no hook). |
| `design-taste-frontend` (taste-skill) | Leonxlnx/taste-skill | New or marketing surfaces, and UI review of pictures of web pages (its checker needs a page in a browser, so app screens are not its job). The pack holds it without its 38 MB of assets (`^assets` in `skills.lock`); `cloud-setup.sh` installs the full copy as a user skill. |
| `visual-explainer` | nicobailon/visual-explainer | Animated replays of async or stateful flows. |
| `floorplan` | haydenschmitty/floorplan | Whole-app or cross-repo map. |
| `icm-architect` | RinDig/icm-architect | Folder-as-architecture workspaces (Context map, Record library); the owner's context repo is built with it. |
| `projections` | githubnext/projections | Code-derived structural diffs. Definitions live here under `projections/<repo>/`, copied in for a run, never committed to the product repo. |
| `design-os` | jangtrinh/design-os | DESIGN:OS CLI router; run `npx ease-design@0.7.1`. Skip its `self_check.py`: it checks design-os's own repo. |
| `market-gaps` | own | Is a market worth building for: collects complaints and paid work, applies pass marks set in advance, ends in build, test further or drop. Used in `app-playbook` stage 1. Its script only collects public rows and counts tagged ones. |
| `peer-survey` | own | 3 to 5 peers before inventing a screen, flow or architecture. |
| `prototype` | own | A new screen or flow, polished and clickable, from the app's real components on made-up data, before it is wired. Its script only runs the app's own Vite on one page. Matt Pocock's `prototype` and pstack's playbook were read first: both make rough code to throw away. |
| `humanizer`, `copywriting` | blader/humanizer, own | User-facing copy in the owner's voice (`me/voice/copy.md` in the owner's private `home` repo, never in this public one). |
| `product-marketing`, `marketing-plan`, `launch`, `social`, `content-strategy`, `influencer-marketing`, `video`, `customer-research`, `pricing`, `offers`, `paywalls`, `aso`, `onboarding`, `referrals`, `marketing-loops`, `community-marketing`, `sales-enablement` | coreyhaines31/marketingskills | In `launch-skills/`, read when launching. Go-to-market: positioning context (`.agents/product-marketing.md` in the product repo), plan, organic social and creator content, pricing, app-store and paywall, sales collateral. Its own `copywriting` is left out: the owner's wins, and any copy these skills draft goes through `humanizer` before it ships. |
| `launch-video` | own | A short vertical video of our own app, from one story to a finished file: real footage from the repo's filming script, edited in HyperFrames, measured, judged by a fresh reviewer. Its scripts only join ffmpeg and HyperFrames together. |
| `open-prose` | openprose/prose | Runs a `contracts/` file: work that repeats and has a result someone can check. Not for live chat, one-off asks, or rules that must never break (those are code). Pinned, because the format still changes; its examples are left out. |
| `effect-ts` | Effect-TS/skills | Official Effect v4 setup: install `effect`, and read the `AGENTS.md` that ships in `node_modules/effect/` before writing Effect code. Its v3-to-v4 migration skill is left out (no v3 code to migrate). |
| `app-playbook` | own | The seven steps every ask goes through, with one main skill each. Then the owner's stage map for building an app, idea to paying users: per-stage done-when, defaults learned from shipped apps (desktop first, free-first distribution, local-first sensitive data, AI cost, ship and observe), and which skill does each stage. Start here on a new app. |
| `find-skills` | vercel-labs/skills | Search the open skills ecosystem (`npx skills find`); pin what fits here instead of `npx skills add` into a product repo. |
| `shipping-and-launch`, `observability-and-instrumentation`, `security-and-hardening` | addyosmani/agent-skills | Pre-launch checklist and rollout, logs/metrics/alerts, OWASP and dependency hardening. Its spec, idea and interview skills are left out (they stop for human approval before building), and so is its CI skill (assumes hosted CI with required reviews). |
| `electron-best-practices` | jwynia/agent-skills | Secure Electron + React: context isolation, typed IPC, packaging, signing, Playwright tests. Licence is MIT in its frontmatter (the repo has no LICENSE file). Its analysis scripts need Deno. |
| `flutter-build-responsive-layout`, `flutter-add-integration-test` | flutter/skills | Official Flutter skills for adaptive layouts and user-flow integration tests. Its architecture skill is left out: product repos keep their own layer rules. |
| `owner-request` | own | Every ask from the owner, from message to proven result: `scripts/requests.py` records it as an issue in the (private) product repo, shows who owns what, and closes it only with evidence per "Done when" item. Names which skill runs at each step. |
| pstack: `poteto-mode` and its playbooks, `architect`, `how`, `why`, `interrogate`, `thermos`, `blast-radius`, `create-verification-skill`, `maintain-verification-skill` and their formal twins, `statechart`, `unslop`, `typescript-best-practices`, the 25 `principle-*` skills and the rest | michael-denyer/pstack-claude | The whole stack at one commit, with its four agents in `.claude/agents/`. `poteto-mode` routes a build to its playbook. Its SessionStart hook is left out: `owner-request` does the routing. The principles and the TypeScript baseline load by themselves. |
| `grill-with-docs`, `grill-me`, `ask-matt`, `to-spec`, `to-tickets`, `implement`, `implement-spec`, `wayfinder`, `triage`, `improve-codebase-architecture`, `retro`, `handoff`, `to-questionnaire`, `wait-what`, `setup-matt-pocock-skills`, `pr`, `diagnosing-bugs`, `wizard`; and `grilling`, `domain-modeling`, `codebase-design`, `research`, `writing-for-agents`, which the others call | mattpocock/skills | Matt Pocock's set at one release. The first group runs only when the owner types it; `ask-matt` says which one fits. His `prototype`, `tdd`, `teach` and `code-review` are left out because those names are taken: a skill of his that calls one gets ours, pstack's or Claude Code's. They keep the glossary in `GLOSSARY.md`; in a repo that already has one in `CONTEXT.md` (CareHub), read and update that file and create no second one. |
| `correct`, `no-comments` | adapted from pstack | Turn a repeated mistake into a failing check; strip narration comments. |

## Checks (diff-only)
```sh
(cd .claude/skills/humanizer/scripts && python3 -m unittest test_add_pair)   # when humanizer's script changes
(cd .claude/skills/owner-request/scripts && python3 -m unittest test_requests)   # when its script changes
(cd .claude/skills/market-gaps/scripts && python3 -m unittest test_market)   # when its script changes
bash -n templates/*.sh scripts/*.sh .claude/skills/visual-review/scripts/*.sh   # when a shell script changes
scripts/sync-skills.sh <name> && git diff --stat           # after bumping a commit in skills.lock
```

## Rules
- Research, in every repo: the main model decides, cheap ones read (owner, 23 Dec 2026). Send web searches and pages to `web-fetcher` agents, several at once, and work from their extracts; TinyFish and Parallel do the searching where a session has them. A skill that starts another kind of agent to read gets `model: haiku` on that call, because an agent with no model set runs on the main one. Without `web-fetcher`, a Haiku agent with the same brief does it. Open a page yourself only when a decision hangs on its exact wording or the reader could not open it, and say which.
- Prefer an upstream skill to writing one. Own skills are markdown, except glue that saves every run tokens (owner, 16 Dec 2026): `visual-review/scripts/` and `templates/` wire upstream tools together and draw nothing themselves, except the interactive screen flow page in `projections/<repo>/screens/` (`flow_page.py`, owner asked for it 16 Dec 2026: no upstream tool shows real screenshots in a clickable flow inside an Artifact), and the screen atlas page (`visual-review/scripts/atlas.py`, owner asked 17 Dec 2026 for one kept-current page of every screen and detail state), `prototype/scripts/bundle.mjs` (owner asked 22 Dec 2026 for a prototype to click before wiring), and `market-gaps/scripts/market.py` (owner asked 22 Dec 2026 for a repeatable market check: it collects public rows and counts tagged ones, the reading stays with the agent). Lifecycle scripts live in `scripts/` and `templates/`.
- Keep skills portable: no paths into one machine. A skill that needs a local-only tool says so in its `SKILL.md`.
- No blocking hooks (`{"decision": "block"}`), no daemons, no polling loops. Safety checks are advisory.
- Skills describe preferences and outcomes, not gates. Change the seven steps in `app-playbook` only when a mistake repeats. The one approval before building is the `prototype` of a new screen or flow (owner, 22 Dec 2026); add no other.
- Setup scripts fail loudly: no `|| true`. Pin every download by commit, version or checksum.
- Third-party text keeps its license: in its folder, and in `NOTICE` for adapted copies.
