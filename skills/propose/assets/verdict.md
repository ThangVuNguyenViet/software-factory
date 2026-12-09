# The owner's verdict on the explainer

The idea: {idea}
Explainer: {explainer}

If the explainer starts with `skipped:`, do not ask the owner: return `approved` as `ship` and `explainer_url` empty.

Otherwise resume the domain-explainer run at its `publish` step, then raise owner gate 1 as a one-question page that shows the explainer: `bin/dispatch ask <task> --question "<what the idea is>: ship it?" --option "Ship (recommended) | <what it leads to>" --option "Changes | <what it leads to>" --option "Drop | nothing is filed" --context "<why now>" --visual <page>`. The page is served at localhost:8765 and opens in his Chrome; his answer comes back to you as a message. Never an Orca decision gate or options on an item (ADR 0046).

- On `Changes`, apply the note to the explainer's JSON and run the domain-explainer procedure again, publishing from the same path so the tab stays the same. At most two rework rounds; after that, stop and ask the owner on a one-question page whether to drop the idea.
- On `Ship`, return `approved` as `ship` and `explainer_url` as the page's path.
- On `Drop`, return `approved` as `drop` and `explainer_url` as the page's path. Nothing is filed.
