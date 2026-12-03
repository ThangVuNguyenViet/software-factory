# software-factory: the flow

Matt Pocock's skills flow (`/ask-matt` is the full map) plus the owner's additions. Each skill hands off to the next; the order of steps lives in the skills, not in a config. Work runs in Orca workers. The owner types only **`/batch-grill-me`**, **`/to-spec`**, **`/implement-spec`** and **`/retro`**.

## The flow

1. **Idea.** Whoever proposes it raises **owner gate 1** (Orca decision gate: Ship / Changes / Drop).
2. **`/batch-grill-me`** sharpens the ideas by interview and writes the ADRs and `GLOSSARY.md` (`/domain-modeling`). Foggy, multi-session work goes through `/wayfinder` first.
3. **`/research-and-product-design`** for anything with a screen: brief-fit table (`bin/brief-ledger`), research and competitors (`procedures/ui-research` for BIG UI), journeys, the **prototype on `prototype/<name>`**, then the side-by-side. It raises **owner gate 2** (prototype and side-by-side; approve only with no "worse" row). Without a screen, `/prototype` answers a logic question.
4. **`/to-spec`**, then **`/implement-spec`**: tickets as a task graph, built test-first (`/tdd`), reviewed by `/code-review`. `/diagnosing-bugs` for a bug.
5. **Review page** (`/review-artifact`): before/after sliders, archify graphs, Built on top of, Reuse, the diff. It raises **owner gate 3**: `orca orchestration gate-create --task <id> --question "<owner/repo>#<pr> at <head sha>: Merge, Send back or Hold?" --options '["Merge","Send back","Hold"]'`.
6. **Merge** through `bin/ship merge <pr> --commit <head>`, after the four merge checks.
7. **`/retro`** looks back and turns each recommendation into a ticket or `won't do: <why>` (`bin/sdlc retro-check`).

## The merge checks (`sdlc/merge-checks.json`, `bin/sdlc check --gate merge`)

Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): the checks print what a PR lacks and `bin/ship merge` merges on the owner's command either way.

1. The PR description links a review page that names the head commit.
2. The person's Merge is recorded for that head: a resolved Orca decision gate whose question names the repository, the PR and the head, copied into the ship ledger.
3. `local/gate` succeeded on the head (`bin/ship gate`, or the train).
4. Every bullet under Not done / Still missing and every `STUB(...)` links an open ticket.

software-factory itself needs only 3 and 4 and merges locally to main. Repositories and their review mode are in the same file; `bin/sdlc sync write <repo>` writes the review block into each repository's AGENTS.md.

## Where things live

`bin/ship` gate, merge, train, review page · `bin/sdlc` checks, sync, brief-ledger, retro-check · `loop/` proposes tickets on each merge · `ui/`, `review/`, `design/` build the pages and checks · `skills/` and `procedures/` hold the skills this repository owns.
