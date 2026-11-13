# Check the flow's promises, when several actors or async events meet

The idea: {idea}
Effort: {effort}. The owner's answers: {grill_log}.

## When to offer it

Offer the flow-promises check only when the idea has several actors or async events that can act in any order:

- more than one person on the same thing (a customer and staff, two staff members, the owner and a session),
- a queue, a webhook, a timer or a retry,
- a background workflow, or a machine that sleeps, restarts or crashes in between.

A form, a page, a report or a one-person flow gets none: return `flow` as `skipped: ` followed by one line saying why. So does an idea whose flow already has a checked model under `docs/flows/` that this idea does not change.

Otherwise ask the owner one line, with the recommended answer first: "This has <actors and events>. Check its promises with a model before the tickets? (recommended: yes, about <the cost> of work)". The pilot on the ticket loop cost about one working day and found five broken promises out of six (`docs/research/research-261112-0010-flow-promises-pilot-verdict.md`). If the owner says no, return `skipped: owner declined` and one line of their reason. If nobody is watching and the run must go on, return exactly `skipped: nobody answered the offer`; the tickets step then files the check as its own ticket.

## What the step does

Run bkase's `flow-promises` skill (`github.com/bkase/plugins`, `pstack/skills/flow-promises`; clone it into a scratch folder outside the repo, as `docs/flows/ticket-loop/README.md` shows):

1. Read the code or the design the idea touches closely enough to write one Quint action per thing each actor does and each thing the world does.
2. Propose the promises in the owner's words, and what each one rules out. The owner keeps, changes or drops each one. Only picked promises go into the model and the config.
3. Check them with TLC (the skill's `check`). When the model has more than 500 states the check draws only the bug paths; draw the merged chart with `docs/flows/ticket-loop/merge-chart.mjs` (flow-promises step 5) and name each merge in the README.
4. Replay each broken path as a test against the code, one step per action, marked as an expected failure until a fix lands. A path that does not reproduce is a model error: fix the model, not the test.

## The seed folder

Check it in under `docs/flows/<flow>/` in software-factory, where `<flow>` is a short name (lowercase words joined by dashes):

- `<flow_name>.qnt`, `<flow_name>.cfg` and the view (`view.mts`, and a render-only view for the merged chart when there is one),
- `<flow_name>.mmd` and `.svg` from the last check, and `<flow_name>-full.mmd` and `.svg` when the chart was merged,
- `README.md` like `docs/flows/ticket-loop/README.md`: each promise in the owner's words, whether it holds, the shortest path TLC found, where its replay test lives, what the model leaves out, and the commands that check it again.

The replay tests go in the product's own repository, beside the code they drive. Each broken promise becomes its own ticket for the owner's decision on the fix.

Return JSON with `flow`: the seed folder (`docs/flows/<flow>`), or `skipped: ` and the reason.
