# The owner's verdict on the explainer

The idea: {idea}
Explainer: {explainer}

If the explainer starts with `skipped:`, do not ask the owner: return `approved` as `ship` and `explainer_url` empty.

Otherwise resume the domain-explainer run at its `publish` step: show that page with `runpane panels open --file <page> --yes`, then ask with `runpane notify --ui options --title "<what the idea is>"`, with the choices Ship (recommended), Changes and Drop (the card has a note box). The call waits for the answer.

- On `Changes`, apply the note to the explainer's JSON and run the domain-explainer procedure again, publishing from the same path so the tab stays the same. At most two rework rounds; after that, stop and ask the owner on a card whether to drop the idea.
- On `Ship`, return `approved` as `ship` and `explainer_url` as the page's path.
- On `Drop`, return `approved` as `drop` and `explainer_url` as the page's path. Nothing is filed.
