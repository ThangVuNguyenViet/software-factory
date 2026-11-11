# Write the explainer as JSON

Explain this to the owner as one page: {brief}

Write `{folder}/explainer.json` with `"case": "{case}"`, following `explainer/explainer.schema.json` in the software-factory repository. Scripts check it and draw the page from it, so you write content only, never HTML, SVG, colours or layout. `explainer/examples/sc-4.json` is a complete example: the SC-4 page the owner approved. If `explainer.json` is already there, this is a rework round: change only what the owner asked for.

The owner is not a domain expert, so write for a smart outsider. The page lets them learn the domain, question the client's experts and pitch our tech.

## Before you write

1. Look in `{folder}`, in `explainers/` of earlier sessions' artifact folders (`$AO_DATA_DIR/artifacts/*/explainers/`) and in memory for an explainer of this case. Extend it; don't start over.
2. Read the primary source in full (the use-case page, brief or ticket). Copy its exact words for the problem, the user teams and the success metric. Never paraphrase a domain term into a different one: in SC-4, "free goods" became "promotion", which was wrong. Put every team it names in `source.teams`.
3. Pick **one worked example** (a named shop, an exact quantity, a date, a SKU) and thread it through every block. Put the words that name it in `example.marks`, and mark it invented unless it comes from the source.

## Badges

Every claim carries a badge in its text. Use `{{ok:label}}` when the source says it. Use `{{q:label#question}}` or a bare `{{?#question}}` when we assume it, where `question` is the id of the entry in `questions` that would settle it, or `ours` for what we made up ourselves. Never type ❓ by hand. `source.legend` says what each badge label means.

## The pack, in this order (`sections`)

- **Header**: `headline` is one sentence in plain words: who is stuck, on what. `cases` lists the client's other cases, with this one `here`.
- **`workflow`**: the actors graph. The panels are today (`tone: red`) and with our system (`tone: green`), one lane per actor. Keep to 4–7 lanes and about 15 nodes a panel. `does` sets each step's colour: `waste` (red) is a step we replace or speed up, with its tag naming the waste (waiting, rework, checking, hand-off); `ai` (green) is an AI step we add; `code` (teal) is a plain-code step we add; `people` (gray) is unchanged; `risk` (amber) is a new risk, a new bottleneck, or work still done by hand. Say honestly what is plain code: only an `ai` step may have a label that says AI. Decisions are `shape: decision`, with labelled edges for each branch. A `loop` edge goes back, and a `learn` edge shows a decision training a later step. Give rows top to bottom; a fraction sits a step between two rows. `footer` says what each actor loses today (`loss`) or gains (`gain`). `actors` is the table under the graph: each team by the source's exact name with a plain expansion, what it is responsible for, its steps, what it gains or loses, and a badge. Cover every team the source names, even small ones.
- **`roles`**: who asks for it and why, what comes in, who does the work, what comes out, who receives it. Never write "X wants" for a team that only processes the request. If the source doesn't say who asks, say so with a badge.
- **`steps`**: today's steps in words, numbered like the graph: who, what happens with the worked example, and a badge.
- **`table`** (optional, any number): a question the owner will ask, answered as a table.
- **`preview`**: one clickable screen per actor, showing the moment they first meet the change and what they do next. It is rough on purpose, like a breadboard: the flow matters, not the polish. Each screen has its actor, a title `bar`, `blocks` (messages, notes, buttons, options, tables, queues) and `work`: what does the work at that moment, with the same `does` colours. A button's `go` names the screen it opens. Use `sets` with `each` for screens that repeat for each option, and `extends` with `replace` for a screen that differs from another by a block or two. `note` says, visibly, what is not built yet and what is invented, because a preview looks finished.
- **`real`**: three columns: real, from the client (quoted); told to us or written by us as stand-ins; left for the paid pilot.
- **`glossary`**: every acronym or trade word, one line each. A word the source uses without defining gets a badge naming its question.
- **`questions`**: the page lists `questions` here. One per assumption, ordered by how much the answer would change the build. Ask about past, specific behaviour ("Walk me through the last order you raised. Who asked for it, and why?"), never "Would you use…" or "Do you think…". `data_needed` names the data we need from them and why.
- **`pitch`**: the client's own complaints, each answered by the part of our product that answers it (Before, After, Bridge). Say what our tech does, what is plain code, and what only their real data can prove.

## Feature mode

For a new idea or feature, before its tickets: the same pack, where the client is whoever uses the thing and the source is the grilled answers and the saved research. Today's workflow and the workflow with the idea share the lanes and one worked example. Every actor gets a screen. Every assumption becomes a question, for the client or as an open point on the ticket.

Return JSON with `explainer`: the path of the file you wrote.
