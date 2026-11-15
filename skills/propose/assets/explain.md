# Explain the idea before any ticket exists

The idea: {idea}
Effort: {effort}. Research: {research_file}. The owner's answers: {grill_log}.

Skip this step for a bug fix, a data change or a chore: something with nothing new for people to use. Then return `explainer` as `skipped: ` followed by one line saying why.

Otherwise run the domain-explainer procedure in its feature mode from the software-factory checkout: `bin/sdlc skill-run skills/domain-explainer --input <start.json>`, with `case` a short name for the idea (lowercase words joined by dashes) and `brief` the idea, the research file and the owner's answers. Answer its steps until it pauses at `publish`, then stop: the next step of this procedure publishes and asks the owner. The page it draws carries:

- the actors and use-case diagram (unchanged steps gray, changed steps red, new steps green),
- today's workflow beside the workflow with the idea, in the same swimlanes, with one worked example,
- a clickable screen per actor, showing where each actor first meets the change. Every screen says on it what is not built yet, because a preview looks finished,
- one question for the client or one open point on a ticket for every ❓ assumption.

Rely on the page alone: do not use the `prototype` skill, run the app or start a dev server. Write no `.md` copy of the page.

Write the explainer's folder in `{folder}/explainer.txt`, and return JSON with `explainer`: the page's file that the domain-explainer run built.
