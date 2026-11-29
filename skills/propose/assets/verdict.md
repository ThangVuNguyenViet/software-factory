# The owner's verdict on the explainer

The idea: {idea}
Explainer: {explainer}

If the explainer starts with `skipped:`, do not ask the owner: return `approved` as `ship` and `explainer_url` empty.

Otherwise resume the domain-explainer run at its `publish` step: show that page (open it in Orca's browser: `orca tab create --url file://<page> --split right --focus`), then raise owner gate 1 as an Orca decision gate on your task: `orca orchestration gate-create --task <id> --question "<what the idea is>: Ship, Changes or Drop? <page path>" --options '["Ship","Changes","Drop"]'`, Ship being the recommended answer. The coordinator resolves it with the owner's answer.

- On `Changes`, apply the note to the explainer's JSON and run the domain-explainer procedure again, publishing from the same path so the tab stays the same. At most two rework rounds; after that, stop and ask the owner on a card whether to drop the idea.
- On `Ship`, return `approved` as `ship` and `explainer_url` as the page's path.
- On `Drop`, return `approved` as `drop` and `explainer_url` as the page's path. Nothing is filed.
