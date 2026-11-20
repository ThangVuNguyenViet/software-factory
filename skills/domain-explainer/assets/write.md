# Write the explainer as JSON

Explain this to the owner as one page: {brief}

Write `{folder}/explainer.json` with `"case": "{case}"`, following `explainer/explainer.schema.json` in the software-factory repository. Scripts check it and draw the page from it, so you write content only, never HTML, SVG, colours or layout. `explainer/examples/sc-4.json` is a complete example: the SC-4 page the owner approved. If `explainer.json` is already there, this is a rework round: change only what the owner asked for.

The owner is not a domain expert, so write for a smart outsider. The page lets them learn the domain, question the client's experts and pitch our tech.

## Before you write

1. Look in `{folder}`, in `explainers/` of earlier sessions' artifact folders (`$AO_DATA_DIR/artifacts/*/explainers/`) and in memory for an explainer of this case. Extend it; don't start over.
2. Read the primary source in full (the use-case page, brief or ticket). Copy its exact words for the problem, the user teams and the success metric. Never paraphrase a domain term into a different one: in SC-4, "free goods" became "promotion", which was wrong. Put every team it names in `source.teams`.
3. Pick **one worked example** (a named shop, an exact quantity, a date, a SKU) and thread it through every block. Put the words that name it in `example.marks`, and mark it invented unless it comes from the source.

4. **Trace the code before you write a claim or a measure.** For every claim made to the client (application, deck, proposal, screen copy) and every success measure, find the file and line that backs it, a test, or a live check you ran now (say what you ran). Read the code, not its comments or the docs. If nothing backs it, write `not built`. A method recorded as dropped is not working; a sender named on screen that sends nothing is not built.
5. **File a ticket for every `not built`** (`bin/sdlc file-tickets`), and put its issue URL in `ticket`. Before the ticket stage, write `"ticket": "to file"` and file them straight after the owner's verdict; `bin/ship check-explainer --strict` refuses `to file`, and the ticket stage runs it.

## One model, many lenses

The page is one picture seen through different lenses, never separate content. `journey` is the one step table of the worked example (id, who, what, the preview screen if any). Every other block names those step ids: measures and guard checks (`steps`: where the data is produced, what they guard), `system.services[].steps`, `dataflow.inventory[].steps`, `dataflow.models[].steps`. The check refuses an unknown id, a step no component serves and a step that reads or writes no data. Each diagram carries `po`, one line for the product owner; the diagram is the technical manager's reading.

## Lens rules

- **Lens 1, brief to value** (the seven questions are adapted from affaan-m/ecc `skills/product-lens`, MIT): `value` answers who exactly, the pain quantified, why now, the 10-star version (`ten_star`, optional), the MVP, the anti-goal, and how we will know it works: `metric` is the id of a measure with a formula, never "vibes".
- **Lens 5, success metrics and evaluators**: for every journey step that has a model in it, call the `llm-evaluation` skill to pick the evaluator (precision@K or recall for retrieval, an LLM judge with a rubric, human rating, A/B) and record it in that model's `evaluator`, with the file that runs it or `not built` and a ticket. Do not copy that skill's content here.
- **Lens 6, system design** (the rule is adapted from softaworks/agent-toolkit `c4-architecture`, MIT): `context` and `containers` always; `components` and `deployment` only when they add something the container diagram cannot show.
- **Lens 2, domain** keeps the statechart (`workflow`) and its lanes. Diagrams in this version are Mermaid; drawing them with archify and linking its HTML is sf#291.

## Badges

Every claim carries a badge in its text. Use `{{ok:label}}` when the source says it. Use `{{q:label#question}}` or a bare `{{?#question}}` when we assume it, where `question` is the id of the entry in `questions` that would settle it, or `ours` for what we made up ourselves. Never type ❓ by hand. `source.legend` says what each badge label means.

## The pack, in this order (`sections`)

- **Header**: `headline` is one sentence in plain words: who is stuck, on what. `cases` lists the client's other cases, with this one `here`.
- **`workflow`**: the actors graph. The panels are today (`tone: red`) and with our system (`tone: green`), one lane per actor. Keep to 4–7 lanes and about 15 nodes a panel. `does` sets each step's colour: `waste` (red) is a step we replace or speed up, with its tag naming the waste (waiting, rework, checking, hand-off); `ai` (green) is an AI step we add; `code` (teal) is a plain-code step we add; `people` (gray) is unchanged; `risk` (amber) is a new risk, a new bottleneck, or work still done by hand. Say honestly what is plain code: only an `ai` step may have a label that says AI. Decisions are `shape: decision`, with labelled edges for each branch. A `loop` edge goes back, and a `learn` edge shows a decision training a later step. Give rows top to bottom; a fraction sits a step between two rows. `footer` says what each actor loses today (`loss`) or gains (`gain`). `actors` is the table under the graph: each team by the source's exact name with a plain expansion, what it is responsible for, its steps, what it gains or loses, and a badge. Cover every team the source names, even small ones.
- **`roles`**: who asks for it and why, what comes in, who does the work, what comes out, who receives it. Never write "X wants" for a team that only processes the request. If the source doesn't say who asks, say so with a badge.
- **`steps`**: today's steps in words, numbered like the graph: who, what happens with the worked example, and a badge.
- **`table`** (optional, any number): a question the owner will ask, answered as a table.
- **`preview`**: one clickable screen per actor, showing the moment they first meet the change and what they do next. It is rough on purpose, like a breadboard: the flow matters, not the polish. Each screen has its actor, a title `bar`, `blocks` (messages, notes, buttons, options, tables, queues) and `work`: what does the work at that moment, with the same `does` colours. A button's `go` names the screen it opens. Use `sets` with `each` for screens that repeat for each option, and `extends` with `replace` for a screen that differs from another by a block or two. `note` says, visibly, what is not built yet and what is invented, because a preview looks finished.
- **`value`**: brief to value: the problem in the client's words (quoted, with source), who has it, and `metric`, the id of the success measure that is the client's own metric.
- **`journey`**: the step table above, one row per step of the worked example.
- **`success`**: each `measures[]` entry has the client's words (quoted, with source), name, formula, unit, baseline, target, the data it needs and where it comes from, the client-side owner, when and how often, its `steps`, and `validator`: `{ref: "path:line" | "test: file" | "live: what ran"}` or `{ref: "not built", ticket}`. `guards[]` are the checks that keep output honest (a quote checked word for word, numbers against cited lines, a holdout, a rules filter), each with `steps` and `evidence`. A measure or guard with neither a reference nor a ticket fails.
- **`system`**: `context` is a Mermaid flowchart of people by role, client systems and files, third parties, our services and the model. Colour by class, never `classDef`: `:::model` green, `:::code` teal (our plain code), `:::people` gray (people and the client), `:::third` amber; `:::unbuilt` and dashed links (`-.->`) for what is not built or not wired. `services[]`: name, what it does, kind (code, model, storage), port or endpoint, steps, evidence. `third_parties[]`: who pays and the projected price.
- **`dataflow`**: `diagrams[]` in the same classes: every input, how it is read, where it is stored, each step labelled code or model, outputs, the screen, schedules, the checks that refuse bad output. `inventory[]`: data, shape, comes from (client, our capture, third party, generated), format and frequency, real or generated today (`status`), steps, what the pilot needs. `models[]`: each model call with purpose, input, output schema, the guarding check, steps and evidence. If the JSON grows past about 600 lines, keep it in one file but write the diagrams and tables last, from the journey.
- **`claims`**: every claim made to the client, where it was said, and its `evidence` (same shape as a validator). In feature mode: the ticket's own promises.
- **`today`**: `real`, `generated` and `pilot` (what the pilot needs, from the client or a third party, with the projected price).
- **`real`**: three columns: real, from the client (quoted); told to us or written by us as stand-ins; left for the paid pilot.
- **`glossary`**: every acronym or trade word, one line each. A word the source uses without defining gets a badge naming its question.
- **`questions`**: the page lists `questions` here. One per assumption, ordered by how much the answer would change the build. Ask about past, specific behaviour ("Walk me through the last order you raised. Who asked for it, and why?"), never "Would you use…" or "Do you think…". `data_needed` names the data we need from them and why.
- **`pitch`**: the client's own complaints, each answered by the part of our product that answers it (Before, After, Bridge). Say what our tech does, what is plain code, and what only their real data can prove.

## Feature mode

For a new idea or feature, before its tickets: the same pack, where the client is whoever uses the thing and the source is the grilled answers and the saved research. Today's workflow and the workflow with the idea share the lanes and one worked example. Every actor gets a screen. Every assumption becomes a question, for the client or as an open point on the ticket. `value`, `journey`, `success`, `system`, `dataflow`, `claims` and `today` still apply; `claims` are the ticket's own promises, and a success measure is the idea's own test of itself.

Return JSON with `explainer`: the path of the file you wrote.
