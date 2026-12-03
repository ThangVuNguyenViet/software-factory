# software-factory: the flow

Matt Pocock's skills flow (`/ask-matt` is the full map) plus the owner's additions. Each skill hands off to the next; the order of steps lives in the skills, not in a config. Work runs in Orca workers. The owner types only **`/batch-grill-me`**: that one session then goes on by itself through `/to-spec` and, for small and medium work, `/implement`, pausing only at owner gate 2 and owner gate 3. A retro (`/retro`) runs only when the owner asks for it.

## The flow

1. **`/be-ambitious`** on the raw idea, before research: an optional step the agent may choose to use. At this stage it stops after the plan and the rewritten prompt and does not start building.
2. **Research**, "steal before invent": `research` for facts from primary sources in any domain; `peer-survey` for UI or backend peers and state of the art (3 patterns to copy, 2 to avoid); `ui-research` for a full crawl, big UI only.
3. **Idea.** An idea the owner types himself needs no gate: he is the proposer. An idea the loop or another agent proposes raises **owner gate 1** (Orca decision gate: Ship / Changes / Drop).
4. **`/batch-grill-me`** sharpens the ideas by interview and writes the ADRs and `GLOSSARY.md` (`/domain-modeling`). Foggy, multi-session work goes through `/wayfinder` first.
5. **`/research-and-product-design`** for anything with a screen: a lightweight `/prototype` (UI) built with `impeccable` on top of the repo's existing design patterns (components, tokens, `DESIGN.md`), on a `prototype/<name>` branch, plus the journey graph (Archify; the same artifact as the saved UI screen-flow map). Its prototype is reviewed with the spec at **owner gate 2** (step 6). A side-by-side against a competitor is optional. Without a screen, `/prototype` answers a logic question.
6. **`/to-spec`**, which the same session starts by itself once the grill is done, without waiting for the owner to type it; then **`/to-tickets` for large work only**. The session pauses here at **owner gate 2**: the owner reviews the spec (and, for screen work, the prototype) and answers.
7. **Build** is a fork. `/diagnosing-bugs` for a bug.
   - **Small and medium work:** the same session goes straight on to `/implement` in place, without waiting for the owner to type it (Opus, medium effort); it runs `/tdd` where it can and `/code-review` itself. One worker builds.
   - **Large work:** `/to-tickets`, then one worker per ticket running `/implement`, each ticket its own PR. A ticket blocked by an open-PR ticket stacks on that branch (the ticket loop reads this). `/implement-spec` stays available when the owner wants one integration branch with parallel subagents.
   - **UI work loads the UI skills (advice).** The trigger is the spec or ticket saying it touches screens: the spec has a **Screens affected** line (the screens and states, or `none`; the grill marks it, `skills/to-spec` has the template line) and each ticket copies it (`/to-tickets` is external, so the ticket author copies the line), and where the repo has an affected-screens script (baron: `pnpm ui:affected`) it confirms from the diff. When it does, the build session loads the repo's UI skills and files before it writes UI code: `impeccable` (web; `impeccable-flutter` for Flutter) plus the repo's `DESIGN.md` and `PRODUCT.md` where they exist, and the repo's own UI skills (hackathon: `ui-placement-flow`, `ui-research`). It builds with the repo's existing components, patterns and tokens, and runs the repo's UI checks (baron: `pnpm test:ui`, `pnpm ui:check` for routes and state coverage; hackathon: its screen-flow check). A change with no screens does not load them: a loaded skill stays in context and costs cached tokens on every later turn. `/implement` is Matt Pocock's skill, installed outside this repo, so it is not edited; it already branches on UI work through its own `ui-checks.md` (affected screens, `web-design-guidelines`, rendered verification), and this rule sits in front of that branch.
   - **Independent review.** One fresh Opus session at medium effort, an Orca worker (so the owner can see it), not the author. It reviews the code and, for a diff that changes screens only, the app UI (it loads the UI skills only then; see the next section). One round: its findings go to the implementor once, who fixes them, and the work goes to the review page and owner gate 3. This one session replaces the separate code-review and app-UI helpers. A quick or small change with no UI gets no review.
8. **Review page** (`/review-artifact`): before/after sliders, archify graphs, Built on top of, Reuse, the diff. It is built once for the reviewed head and rebuilt only when the owner asks for a change, never on a rebase or a re-run (owner preference, 2026-12-03). It raises **owner gate 3**: `orca orchestration gate-create --task <id> --question "<owner/repo>#<pr> at <head sha>: Merge, Send back or Hold?" --options '["Merge","Send back","Hold"]'`.
9. **Merge** through `bin/ship merge <pr> --commit <head>`, after the four merge checks.

Visual review applies to the owner's app UI only, never to our own diagrams or pages (owner, 2026-12-03): do not screenshot, view, judge or fix the picture of a graph, flowchart, diagram, review page, explainer or chart we generate; check its build or finalize receipt, file size and contents instead.

## Sessions (advice, not rules)

Scripts and pages never refuse on any of this. It saves tokens: the prompt cache goes cold after about 5 minutes idle, and compacting or restarting just for size throws it away, so do neither for size alone.

- **Research** (steps 1-2: `/be-ambitious`, `research`, `peer-survey`) runs in its own session on a cheaper model (Sonnet; Haiku for pure page reads) and leaves a file. It does not fill the Opus window.
- **One main session runs the chain on its own:** the grill, prototype decisions, `/to-spec` (and `/to-tickets` for large work) stay in one Opus session at medium effort, and it goes from one to the next without the owner typing `/to-spec` or `/implement`. It stops only at owner gate 2 (spec, and the prototype for screen work) and owner gate 3 (review page, Merge).
- **One main session runs from the grill through the review artifact.** Skills load as they are needed and then stay in context, so each one costs cached tokens on every later turn: load a skill when the step needs it, not ahead of time.
- **Small and medium builds** continue in that same session: spec and decisions are already in context, the cache is warm, there is no handoff.
- **Keep research and review out of the main session, each in its own context:**
  - **Research** (see the first bullet): a cheaper model that leaves a file.
  - **Independent review:** one fresh Opus session at medium effort, an Orca worker, one round. It reads the code, and for a diff that changes screens it also judges the app UI with the UI skills loaded, because screenshots are heavy and would stay in the main context for every later turn. For UI it reads the repo's saved baselines (`docs/ui/baseline`, or the repo's equivalent) as its "before", and notes any difference between its own capture and the promoted images. The author's session may still run `/code-review` as a first pass. A quick or small non-UI change needs no review.
- **UI skills** come into a session only when the work touches screens (the Screens affected line, step 7). The default set is `impeccable` for web or `impeccable-flutter` for Flutter, with the repo's `DESIGN.md`, `PRODUCT.md` and own UI skills. Others in `~/.agents/skills` for a named need: `design-os-designer` (shape, polish and prove a UI with the ui gate), `web-design-guidelines` (accessibility and interaction audit; `/implement` reads it itself), `reference-study`, `visual-critique`, `frontend-design`, `taste-skill`, `ui-ux-pro-max`, `designer-master`, `design-os`.
- **The owner can steer at any time.** A new thought or a change in the middle of the session is folded into the work in progress. An unrelated task is fine in the same session: note it on its own item or branch, and when it is a different repository, in that repository's own checkout.
- **Large builds:** a fresh session per ticket, starting from the ticket, one PR each, stacked on an open-PR blocker.
- Reuse a cache-warm worker for each step when one exists on the repo (`orca worktree ps`); start a new one only when none does.
- **Before a worker is released,** it runs `bin/worktree-tidy` in its own worktree (`~/Workspace/software-factory/bin/worktree-tidy`). Orca keeps a merged branch's worktree while any file is uncommitted, and 17 of 77 were kept that way on 2026-12-03; the helper deletes only untracked generated files (`.DS_Store`, `.archify/`, `test-results/`, `playwright-report/`, a root `pnpm-lock.yaml` the repo does not track), prints each, and leaves real work, review manifests and review pages alone. Commit or discard what it names. It never blocks.

## The merge checks, advisory helpers (`sdlc/merge-checks.json`, `bin/sdlc check --gate merge`)

Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): the checks print what a PR lacks and `bin/ship merge` merges on the owner's command either way.

1. The PR description links a review page that names the head commit.
2. The person's Merge is recorded for that head: a resolved Orca decision gate whose question names the repository, the PR and the head, copied into the ship ledger.
3. `local/gate` succeeded on the head (`bin/ship gate`, or the train).
4. Every bullet under Not done / Still missing and every `STUB(...)` links an open ticket.

software-factory itself needs only 3 and 4 and merges with `gh pr merge <n> --merge --match-head-commit <sha>`, never a push to main. Repositories and their review mode are in the same file; `bin/sdlc sync write <repo>` writes the review block into each repository's AGENTS.md.

## Where things live

`bin/ship` gate, merge, train, review page · `bin/sdlc` checks, sync, brief-ledger, retro-check · `loop/` proposes tickets on each merge · `ui/`, `review/`, `design/` build the pages and checks · `skills/` and `procedures/` hold the skills this repository owns.
