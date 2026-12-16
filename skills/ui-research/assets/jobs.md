# List the jobs to try in every product

The screen to build: {topic}

{screen}

The products: {candidates}

A trial that stops at onboarding only scratches the surface. Before trying anything, list the jobs a user does with this screen, from the
first day to daily use, so every product is tried on the same jobs and the trials can be compared.

Write four to six jobs. Cover:
- the first value: the setup that gets a new user to the point where the product works for them;
- the core job, done once from start to finish, the way a user does it every day;
- what happens when the product cannot do it alone (a handoff, an approval, a fallback);
- checking what the product did (a history, a log, a report);
- changing how it behaves (its settings, rules or limits).

Each job is one thing a user wants done, in their words, with `done_when`: the screen or result that shows it is done, specific enough
that someone else could tell from a screenshot. For CareHub's chatbot, for example: "Set up the AI from my shop link" (done when the test
chat answers a product question from the shop), "Answer a customer's first chat", "Hand a chat to a person", "See what the AI answered",
"Change what the AI may say".

Return JSON with `jobs`: a list of {{"id": "<short kebab-case id>", "job": "...", "done_when": "..."}}.
