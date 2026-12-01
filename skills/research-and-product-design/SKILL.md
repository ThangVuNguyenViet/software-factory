---
name: research-and-product-design
description: Take a feature, workstream or open question from ambiguity to an approved design saved in the project's `docs/`. Research first (real current screens or architecture, peer products, code facts, standards), then design rounds drawn on the real product, where the person picks per screen from a comparison grid until they approve one. Covers UI features and system-design features. Heavy: use it when the owner asks for the full version or the work is big new UI. For a quick look at peers before a grill or spec, use `peer-survey`. Use for "research this before we decide", "make a research packet", "design this feature", or before interviewing anyone about a feature.
---

# Research and product design

A person decides on a feature by looking at pages, not by answering a long interview. This skill builds those pages: a research packet with three grounded options, then design rounds until the person approves one.

Order of priority, always: the client's brief first, then what competitors do, then our own additions. A design that drifts from the brief costs more than any missing feature (CMS-2: MILO as the only product, a rule check as the core, a second role).

Start each packet page from [references/template.html](references/template.html) and each comparison grid from [references/compare.html](references/compare.html).

## Step 1: the brief-fit table (before anything is designed)

Read the brief in full, in the client's words. Then write the table to `docs/<feature>/brief-fit.json`, beside the brief:

1. Every numbered brief line maps to the screen or part that serves it.
2. Every other feature is graded **priority 1** (fits the brief), **2** (on par with competitors, naming them) or **3** (our own addition). A feature with no brief line is priority 3 by default.
3. List the screens before and after: the table shows how many screens the brief needs, and which are cut.
4. Show the table to the owner in the chat and wait for their answer. Nothing is designed before they have seen it.

Reference: [references/example-cms-2/fit.json](references/example-cms-2/fit.json) cut 8 screens to 5 plus 1 drawer.

## Step 2: design order

1. **Journey flow graph** (Archify, `node ~/.agents/skills/archify/bin/archify.mjs finalize ...`): each journey's start, steps and end, with a screen budget (every journey ends within 2 screens, except starting a campaign).
2. **Prototype**: click-through, charts from the prototype's chart set (bars by group, trend line, and the heatmap, e.g. action × day: `node archify-additions/charts.mjs heatmap in.json out.html`), built from the journeys with the `impeccable` skill, run through `node <software-factory>/ui/product-ui.mjs [--click <tab>]... prototype.html` (walk each journey with `references/example-cms-2/src/` as the model): no panel over about 3 lines of plain text, no coloured `border-left` stripes, one continuous stacked bar).
3. **Side-by-side page**: `scripts/side_by_side.py rows.json out.html`, one row per screen against the competitor screen that does the same job: Same / Ours adds / Theirs has, and a verdict (better, on par, worse). The script refuses to build with a `worse` row.
4. The owner approves only when no row is worse. The approved prototype is committed on a `prototype/<name>` branch in the client repo, and `docs/<feature>/` links it.

Reference example: [prototype](references/example-cms-2/cms-2-prototype.html), [side-by-side](references/example-cms-2/cms-2-vs-competitors.html), [journey flow graph](references/example-cms-2/cms-2-ui-flow.html), sources in `references/example-cms-2/src/` and `side-by-side/rows.json`.

## Step 3: research, packet and rounds

For big new UI, run the `ui-research` skill here for the real-product trial and the owner's marks on the references. The sections below are the research packet and the comparison rounds; they come after the table and serve it.

## Rules

- Research comes before questions. Ask the person only what the packet can't answer.
- Design for the general capability every customer would use, such as provisioning for any identity provider rather than one customer's. Use each customer's request to test it.
- Code facts come from `origin/main` or a fresh clone, with `file:line` at a named commit.
- Draw every screen from real images: PR screenshots, docs media, public help pages, or a local build of the app. Code and color tokens fill gaps only.
- Never sign in to a product environment or enter credentials. Rebuild a screen you can't reach from code, and say so in Fidelity limits.
- Every outside claim carries a link. Standards and regulations cite the primary source. Mark anything you inferred as **unverified**.
- Use invented sample data. Never put real personal data, such as names or phone numbers, in a page or image.
- Research agents write their notes to files. An agent that can't write returns the full text, and the orchestrator saves it.
- A pick is a recorded direction. The design is final only when the person approves it, and the build waits for their approval of its plan.
- When the work has a progress tracker, update it after each pick or decision.

## The research

Write `research.html` first:

1. **Summary**, one page: the rules in one paragraph, the three or four facts that drive the design, the recommended design, and the one question only the person can answer.
2. **Rules and standards**, each cited to its primary source and section.
3. **Comparable products**: a table of what each does, with links.
4. **Recommended design**: the general capability, what it stores, what it blocks or allows, and the open items.

## The packet (round 1)

Build `round-1/index.html` from the template, keeping its sections in order:

1. **Frame.** The ask in the requester's own words, each quote with its source. The decisions already made, with who made them.
2. **Summary.** The facts that drive the design, linking `research.html`.
3. **Current state.** Real screenshots of every surface the feature touches. For system work, a diagram of how it works today, drawn from the code: the services, data stores and outside systems, and what flows between them. Code facts: what exists, and what is missing.
4. **References.** Three to six peer products, each with its docs link, a real image (or a plain description when none can be fetched), and one line on what to take from it. The standards that apply.
5. **Options.** Three distinct directions, each with its idea, what it is good at, its cost and buildability in one line, the tables and columns it adds (or "none"), every state rendered, and its exact copy. States that are the same in every option go once, under Shared.
6. **Questions.** At most five; zero is fine. Each opens with the recommended answer and its reason, then the alternatives.
7. **Recommendation.** One option, and what the person accepts by taking it.
8. **Fidelity limits.** What was rebuilt from code rather than captured, and which details are illustrative.

## Design rounds

- **UI options.** Draw them with the `impeccable` skill, drawn on the real product. Every state each option covers gets a render: the main path plus empty, first use, error, no permission, feature turned off, and mobile where people use it on a phone.
- **System-design options.** Draw each option on today's diagram with the `archify` skill, keeping unchanged parts as they are and marking what is new. The grid has three rows: the data flow, what happens when an outside system fails or is slow, and what each part trusts.
- A feature with both screens and system work gets both kinds of options in one grid.
- Each round has its own folder, `round-N/`, with its renders in `round-N/shots/` named `option{N}-{row}.png` and its reasoning in `round-N/index.html`. Round 1's `index.html` is the packet page above.
- End every round with `round-N/compare.html`, built from the compare template: one row per screen, state or diagram, one column per option, and one column per earlier round showing the option picked there for the same row. Each cell links its image at full size and has a one-line caption that starts with the option number. The sticky header names each option, its build effort, and your recommendation.
- Ask for a pick per row, such as "library 1, empty library 3". A single favourite for the whole round is also an answer.
- After a single favourite, the next round draws three refinements of it. After per-row picks, the next round draws one combined design in a "Combined" column, fixing each place where screens from different options meet (shared navigation, transitions, copy) and listing each fix in its `index.html`. Use your recommendation for any row the person left open, and say so in its caption.
- After a combined round, ask the person to approve it or name changes.
- Save the approved design to `approved/`: its images, the round it came from, and the decisions behind it. Record each pick in the tracker when there is one. The project's `docs/<feature>/` links it. When `batch-grill-me` or `domain-modeling` is in use, put new terms in GLOSSARY.md and each lasting decision in `docs/adr/`.

## Output

```
<root>/
  index.html              every feature, linked, with its status and one line each
  <feature>/
    index.html            the hub: status, the decisions so far, and links to everything below
    research.html         the research
    notes.md              the research notes behind it
    current/              real screenshots and today's diagram
    refs/                 peer product images
    round-1/              the packet page, compare.html, shots/, and each option's source
    round-N/              each later round
    approved/             the approved design, saved with the brief
```

For a single feature, `<root>` is the folder the person names. Images sit next to the pages as relative files, with no external requests. Publish to the place the person names, and share only with the audience they name.

## Running several features

1. Write one shared brief from [references/shared-brief.md](references/shared-brief.md): the product, the decisions, the sources, the fidelity rules, the output layout. Every agent reads it first.
2. Ask the person which model to use and how many agents may run at once. Launch one agent per feature, in parallel. Each prompt tells the agent to load this skill and read the brief, then names its feature, its slug, the states to cover, and any research files specific to it.
3. When a packet returns, verify its load-bearing claims cheaply before relaying them: grep the cited `file:line`, fetch a cited link, look at a screenshot. Correct the packet or send it back.
4. Build the root index, publish, and give the person the link with each packet's recommendation and questions.
5. Collect the person's picks for every feature in one message. Send each feature's picks back to its agent, which draws the next round. Feature agents never open a grid or ask the person directly.

For a single feature, do the work yourself, and skip the shared brief and the root index.

## After the approval

In order:

1. **Tables.** List every new table and column the approved design needs, each with why existing data can't produce it. The person understands each one, or it is cut. Do this before the spec (`to-spec`).
2. **Brief.** It settles what and why, and links the approved design.
3. **Plan.** It settles how. The person approves it.
4. **Build.**

## Done when

- `research.html` and the round-1 packet have every section, and every claim has its source.
- Every round is rendered on the real product, checked, and laid out in `compare.html`.
- The orchestrator has spot-checked the load-bearing claims.
- The person approved a design, and it is saved in `approved/` with `research.md`, `references.json` and `brief-fit.json` copied under the project's `docs/<feature>/`.
- The pages are published, and linked from the tracker when there is one.
