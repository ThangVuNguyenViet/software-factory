---
name: research-and-product-design
description: Lightweight design step for a feature with a screen. Steal before invent (peer-survey, research), then a /prototype on the UI branch built with impeccable on top of the repo's existing design patterns, plus the journey flow graph. Side-by-side against a competitor is optional. For a quick look at peers on its own use `peer-survey`; for a full crawl of big UI use `ui-research`. Use for "design this feature", "prototype this screen", or before building a new screen or flow. Research only: it never pauses the build for approval.
---

# Research and product design

A person decides on a feature by looking at a screen, not by reading options. Keep it light and spend few tokens: the prototype itself is the design, not separate option images.

The old full version (brief-fit table, research.html, round-1 packet, compare.html rounds, After-approval section) is kept in [references/previous-skill-full-rounds.md](references/previous-skill-full-rounds.md). It is not part of this flow.

## 1. Steal before invent

Before anything is drawn, look at what exists. Pick what fits; the owner's mantra is "steal before invent".

- **`peer-survey`**: peers and state of the art for UI or backend; ends with 3 patterns to copy and 2 to avoid.
- **`research`**: facts from primary sources, in any domain (standards, docs, APIs).
- **`ui-research`**: a full crawl and real trial of each product; only for big UI work. It stays a separate skill.

## 2. Journey flow graph

Draw each journey's start, steps and end with Archify (`node ~/.agents/skills/archify/bin/archify.mjs finalize ...`), with a screen budget (every journey ends within 2 screens, except starting a campaign).

Visual judgement here applies to the prototype's app UI only, never to this graph or any page we generate: check its `finalize` receipt, size and contents, not its picture (owner, 2026-12-03).

This graph is the same artifact as the UI screen-flow map saved in the repo (`journeys.json` plus approved baseline screenshots, item 122). Draw it so it can be saved as that map; this skill does not build the saved map.

## 3. Prototype (UI branch)

Run `/prototype` in its UI mode (`~/.agents/skills/prototype/UI.md`), kept small:

- Build it with the `impeccable` skill, on top of the repo's existing design patterns: its components, tokens and `DESIGN.md` if there is one. Reuse them; do not invent a new look.
- Reuse the prototype UI itself as what the owner looks at; do not draw separate option images.
- Charts come from the prototype's chart set (bars by group, trend line, and the heatmap, e.g. action × day: `node ../interactive-explainer/scripts/charts.mjs heatmap in.json out.html`).
- Optional check: `node scripts/ui/product-ui.mjs [--click <tab>]... prototype.html` (run `pnpm install` in `scripts/ui/` once) (no panel over about 3 lines of plain text, no coloured `border-left` stripes, one continuous stacked bar).
- Commit the prototype on a `prototype/<name>` branch in the client repo, and link it from `docs/<feature>/`.
- Do not stop for approval: the session goes on to implementation, and the owner judges the built PR with `visual-review`.

The worked CMS-2 example (prototype, flow graph, competitor side-by-side) is kept at the git tag `archive/v1-custom-factory` under `skills/research-and-product-design/references/example-cms-2/`.
## 4. Side-by-side against a competitor (optional)

Mostly not needed. When the owner wants it: `scripts/side_by_side.py rows.json out.html`, one row per screen against the competitor screen that does the same job (Same / Ours adds / Theirs has, and a verdict of better, on par or worse).

## Rules

- Research comes before questions. Ask the person only what the survey can't answer, and only when the answer cannot be changed cheaply later.
- Design for the general capability every customer would use; use each customer's request to test it.
- Code facts come from `origin/main` or a fresh clone, with `file:line` at a named commit.
- Every outside claim carries a link. Mark anything you inferred as **unverified**.
- Never sign in to a product environment or enter credentials. Use invented sample data, never real personal data.
- A pick is a recorded direction; put new terms in the repo's `GLOSSARY.md` (if it has one) and each lasting decision in `docs/adr/`.

## System design (no screen)

Draw today's data flow with the `archify` skill, mark what is new, and note what happens when an outside system fails or is slow and what each part trusts. For a logic question use `/prototype` in its logic mode.
