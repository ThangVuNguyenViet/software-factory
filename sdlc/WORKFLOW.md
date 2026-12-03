# software-factory: the flow

Matt Pocock's skills flow (`/ask-matt` is the full map) plus the owner's additions. Each skill hands off to the next; the order of steps lives in the skills, not in a config. Work runs in Orca workers. The owner types only **`/batch-grill-me`**, **`/to-spec`** and **`/implement-spec`**. A retro (`/retro`) runs only when the owner asks for it.

## The flow

1. **`/be-ambitious`** on the raw idea, before research: an optional step the agent may choose to use. At this stage it stops after the plan and the rewritten prompt and does not start building.
2. **Research**, "steal before invent": `research` for facts from primary sources in any domain; `peer-survey` for UI or backend peers and state of the art (3 patterns to copy, 2 to avoid); `ui-research` for a full crawl, big UI only.
3. **Idea.** An idea the owner types himself needs no gate: he is the proposer. An idea the loop or another agent proposes raises **owner gate 1** (Orca decision gate: Ship / Changes / Drop).
4. **`/batch-grill-me`** sharpens the ideas by interview and writes the ADRs and `GLOSSARY.md` (`/domain-modeling`). Foggy, multi-session work goes through `/wayfinder` first.
5. **`/research-and-product-design`** for anything with a screen: a lightweight `/prototype` (UI) built with `impeccable` on top of the repo's existing design patterns (components, tokens, `DESIGN.md`), on a `prototype/<name>` branch, plus the journey graph (Archify; the same artifact as the saved UI screen-flow map). It raises **owner gate 2**. A side-by-side against a competitor is optional. Without a screen, `/prototype` answers a logic question.
6. **`/to-spec`**, then **`/to-tickets` for large work only**.
7. **Build** is a fork. `/diagnosing-bugs` for a bug.
   - **Small and medium work:** one Opus (medium effort) worker runs `/implement` in place; it runs `/tdd` where it can and `/code-review` itself. One worker, no separate reviewer.
   - **Large work:** `/to-tickets`, then one worker per ticket running `/implement`, each ticket its own PR. A ticket blocked by an open-PR ticket stacks on that branch (the ticket loop reads this). `/implement-spec` stays available when the owner wants one integration branch with parallel subagents.
8. **Review page** (`/review-artifact`): before/after sliders, archify graphs, Built on top of, Reuse, the diff. It raises **owner gate 3**: `orca orchestration gate-create --task <id> --question "<owner/repo>#<pr> at <head sha>: Merge, Send back or Hold?" --options '["Merge","Send back","Hold"]'`.
9. **Merge** through `bin/ship merge <pr> --commit <head>`, after the four merge checks.

## Sessions (advice, not rules)

Scripts and pages never refuse on any of this. It saves tokens: the prompt cache goes cold after about 5 minutes idle, and compacting or restarting just for size throws it away, so do neither for size alone.

- **Research** (steps 1-2: `/be-ambitious`, `research`, `peer-survey`) runs in its own session on a cheaper model (Sonnet; Haiku for pure page reads) and leaves a file. It does not fill the Opus window.
- **Grill, prototype decisions, `/to-spec`** (and `/to-tickets` for large work) stay in one Opus session at medium effort, resumed at each step, so the decisions stay in its window.
- **Small and medium builds** continue in that same session: spec and decisions are already in context, the cache is warm, there is no handoff. One-shot Opus, and the same agent runs `/code-review`.
- **Large builds:** a fresh session per ticket, starting from the ticket, one PR each, stacked on an open-PR blocker.
- Reuse a cache-warm worker for each step when one exists on the repo (`orca worktree ps`); start a new one only when none does.

## The merge checks, advisory helpers (`sdlc/merge-checks.json`, `bin/sdlc check --gate merge`)

Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): the checks print what a PR lacks and `bin/ship merge` merges on the owner's command either way.

1. The PR description links a review page that names the head commit.
2. The person's Merge is recorded for that head: a resolved Orca decision gate whose question names the repository, the PR and the head, copied into the ship ledger.
3. `local/gate` succeeded on the head (`bin/ship gate`, or the train).
4. Every bullet under Not done / Still missing and every `STUB(...)` links an open ticket.

software-factory itself needs only 3 and 4 and merges with `gh pr merge <n> --merge --match-head-commit <sha>`, never a push to main. Repositories and their review mode are in the same file; `bin/sdlc sync write <repo>` writes the review block into each repository's AGENTS.md.

## Where things live

`bin/ship` gate, merge, train, review page · `bin/sdlc` checks, sync, brief-ledger, retro-check · `loop/` proposes tickets on each merge · `ui/`, `review/`, `design/` build the pages and checks · `skills/` and `procedures/` hold the skills this repository owns.
