Status: resolved
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Owner Reviews One Visual Page Before A Merge

## Why

Owner, 2026-11-05, on the review page built for PR 303: "the key point is more graphical, visual review before merge. that's all", with token saving through deterministic code or workflow wherever possible, and their earlier specific instructions pruned.

The old routine spent model turns on steps a script can do, and its README still described Pi, Orca and a world without PRs.

## What changes

- `scripts/ship/review-page.mjs` builds the page from a report folder, with no model turn: before and after images with the changed area found by comparing pixels, a slider, Mermaid graphs, the checks, and flags for what is red.
- `.claude/skills/ship-review/` runs the steps in order as an AIP procedure over the existing `ship` command, so an agent only writes the review, the screens and the graphs.
- `scripts/ship/README.md`, `AGENTS.md` and `docs/agents/tests.md` say the rule and point at the procedure. The workflow file and its helpers go.

## Acceptance

- [x] A report folder builds a page without a model turn, tested by `scripts/ship/review-page.test.mjs`.
- [x] The page built from the PR 303 evidence shows the images, the slider and rendered graphs in a browser, with no console error and no sideways scrolling.
- [x] The procedure passes `aip-spec validate`.
- [x] A real PR goes through the procedure to the owner's verdict. This PR is the first.

## Answer

Merged as PR 354, approved commit 113703419. Its first run through the procedure found four gate problems, fixed there.
