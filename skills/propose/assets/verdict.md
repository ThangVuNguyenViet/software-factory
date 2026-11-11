# The owner's verdict on the explainer

The idea: {idea}
Explainer: {explainer}

If the explainer starts with `skipped:`, do not ask the owner: return `approved` as `ship` and `explainer_url` empty.

Otherwise resume the domain-explainer run at its `publish` step: publish exactly that page as one AO artifact (`ao artifact add`, then `ao report --checkpoint --artifact`), and tell the owner in one plain message what the idea is, the link, and `Reply ok, or say what to change.` (no PR exists yet, so this one verdict is a reply). End your turn and wait; never ask the owner to type `ship`.

- On a reply saying what to change, apply it to the explainer's JSON and run the domain-explainer procedure again, publishing from the same path so the link stays the same. At most two rework rounds; after that, stop and ask the owner whether to drop the idea.
- On `ok` (or any plain approval), return `approved` as `ship` and `explainer_url` as the page's link.
- When the owner turns the idea down, return `approved` as `drop` and `explainer_url` as the page's link. Nothing is filed.
