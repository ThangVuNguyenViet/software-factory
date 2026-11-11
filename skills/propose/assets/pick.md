# Pick the idea

Nothing is queued. This is what points at a new idea:

{signal}

The effort's map, read by script (destination, notes, every section of its body, and the frontier of open, unblocked, unclaimed tickets):

{frontier}

Pick the single most valuable open question or missing capability that this signal and the map's destination point at: an open owner decision in its "not yet specified" or fog section, a failing metric, or what the product needs next. Propose only what the product, the owner's open decisions or a failing metric points at; never invent scope. Read the files the map's notes link to before you choose.

Then list the questions only the owner can answer before the idea can be built: product choices, limits, what is in and out. Do not ask what code, the map or a document can answer. Write them in full; do not cap their number, but keep each one short.

Return JSON:

- `idea`: the idea in one plain sentence, as the people who use the product would say it.
- `effort`: the effort's folder name under `docs/wayfinder/` (lowercase words joined by dashes). Use the map's effort when it has one.
- `terms`: 3 to 8 space-separated words to search earlier research and answers with: the product, the idea's nouns, the trade words.
- `questions`: the owner's open questions, each a string.

The run's files are in `{folder}`.
