---
name: domain-explainer
description: Explain a domain, a use case or a new feature to the owner as one page of six blocks or fewer - who is stuck on what, who does what before and after, a data flow whose boxes open to In and Out example data, one context diagram, an optional lifecycle, and questions for the client's expert. One worked example runs through every block. Archify draws every graph; scripts check and assemble the page.
---

# Domain explainer

One page the owner can learn a domain from, question the client's expert with, and decide on. The agent writes content as JSON (Archify candidates plus example rows); scripts check it, draw it and add the click panel. Reference output: `explainer/examples/cms-2/` (the page the owner liked best, 29 Nov 2026).

Never look at the pictures of this page's graphs and diagrams (owner, 2026-12-03: "they're token wasting"): do not screenshot, view or fix a diagram by eye. Check the `finalize` receipts, `check-explainer.mjs` and `check-panel.mjs` output, the file size and the file contents. The page itself may be looked at.

## The six blocks, in order

1. **Headline**: one sentence, who is stuck, on what (the brief's own words). The worked example sits under it. Optional: the one measure as a funnel or a driver tree (`archify-additions/`).
2. **Actors before and after**: two Archify `workflow` diagrams, one lane per actor, 4 to 7 lanes. Red for waste, green for what we add.
3. **Data flow**: an Archify `dataflow` diagram. Click a box: what it does, who owns it, a **real** or **stand-in** badge, an **In** table and an **Out** table of example rows. Click an arrow: one example crossing it. No record shapes or schemas; example values only.
4. **One context diagram**: an Archify `architecture` diagram of people, the client's systems, third parties, our services and the model. No container, component or deployment diagrams.
5. **Lifecycle** (optional): an Archify `lifecycle` diagram, only when a thing moves through states the owner must see.
6. **Questions** for the client's expert: about past, specific behaviour ("Walk me through the last…"), never "Would you use…". Each says why the answer changes the build and which data we need.

Not in the explainer: roles, steps, journey, preview, value, pitch, optional tables, Mermaid swimlanes, statecharts, a glossary section, success measures. Glossary terms go to `GLOSSARY.md`; success measures go to `to-spec`; a rule worth proving goes to `/statechart` at the grill or spec step.

## How

1. **Words first.** Read `GLOSSARY.md` (domain-modeling). Use its terms. List the terms you use in `terms`; the check reports any not in the glossary, and you write each one back through the `domain-modeling` skill.
2. Read the primary source in full. Copy its exact words for the problem and the users; never rename a domain term. Look for an earlier explainer of this case and extend it.
3. Pick **one worked example** (a named trialist, shop, SKU, quantity, date). Put the words that name it in `example.marks`, mark it invented unless the source gives it. It must appear in the headline, the actors-after diagram and the data flow examples.
4. Trace the code before you write what is real. A box whose data comes from the client or a live system is `real`; data we wrote is `stand-in`. A step the code does not do gets a ticket (`bin/sdlc file-tickets`).
5. Write the files in `explainers/<case>/` (shapes: `explainer/explainer.schema.json`, example: `explainer/examples/cms-2/`):
   - `explainer.json`: `case`, `headline {stuck, on, measure?}`, `example {name, summary, marks, invented}`, `actors {before, after}`, `dataflow {candidate, examples}`, `context`, `lifecycle?`, `questions`, `terms`.
   - the Archify candidates (`actors-before.json`, `actors-after.json`, `dataflow.json`, `context.json`) and `dataflow-examples.json`: for each box id `{does, who, badge, in: [blocks], out: [blocks]}`, for each flow id `{what, data: block}`; a block is `{t: "table", label, cols, rows}`, `{t: "msg", text}` or `{t: "note", text}`.
6. Check: `node explainer/check-explainer.mjs explainers/<case> --glossary GLOSSARY.md`. Fix every line it prints.
7. Draw: `node explainer/render-explainer.mjs explainers/<case>`. It runs `archify finalize` on each diagram, adds the In/Out panel (script step, no model), and writes `index.html`.
8. Prove the panel: `node explainer/check-panel.mjs explainers/<case>/blocks/dataflow.html` hovers every box and arrow in headless Chrome and must show In and Out on all of them. It also fails when the panel covers the graph or Archify's toolbar, or when the presentation stage does not go full screen. The owner reads the graph and the example side by side (owner, 2026-11-29: "the example data panel should open on hover, and shouldn't take invading space to the graph", and "I can't full screen it"), so the panel is a column the graph makes room for, hover opens it and a click keeps it.
9. Ask the owner Ship or Changes on a one-question page that shows the explainer: `bin/dispatch ask <task> --question "Ship this explainer?" --option "Ship (recommended) | <what it leads to>" --option "Changes | <what it leads to>" --context "<the idea in one line>" --visual <path>/index.html`, served at localhost:8765 and opened in his Chrome; never in chat and never as a file:// tab (legacy-ok: names the old way). After Changes, edit the JSON and run steps 6 to 8 again.

## Rules

- Never write HTML, SVG or layout. Change the JSON and draw again. A page that puts a drawn graph in a frame gives the frame `allow="fullscreen *" allowfullscreen`, or the graph's full-screen button stops at the frame's edge.
- Never type a badge by hand on a box: it comes from `badge` in the examples.
- Plain words on boxes: no jargon tags; name a model plainly and say what it does. Only an AI step may say AI.
- Use headless Chrome through the scripts; never take focus from the owner's browser.
- Keep `explainer.json`, the candidates and `index.html` with `blocks/` in the folder; write no `.md`, `.mmd` or `.png` copy.
