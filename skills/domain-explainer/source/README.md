# Where this procedure comes from

Compiled from the domain-explainer skill the owner set on 2026-11-06 (research: `/mnt/project-files/research/domain-explainer-2026-11-06.md`), and from software-factory#15, approved on 2026-11-07, which moved everything deterministic out of the model.

- The pack, its order and its checks before posting are that skill's. The agent's half is in `assets/write.md`.
- The page's layout, colours, badges, legend and swimlane graph are the SC-4 explainer's (https://claude.ai/artifact/DfCAhM98JBcN9idEHcgNQk), drawn by `explainer/render-explainer.mjs` from `explainer/explainer.schema.json`. `explainer/examples/sc-4.json` is that page as data.
- The skill once drew the actors graph in Mermaid. The SC-4 page, which the owner approved, replaced it with a hand-placed swimlane SVG, and the renderer follows SC-4.

Run it from a software-factory checkout with `bin/skill-run skills/domain-explainer --input start.json`, where `start.json` holds `case` and `brief`. `aip-spec validate skills/domain-explainer` checks the format.

The skill saved in the owner's claude.ai account cannot be changed from a repository. `account-skill.md` beside this file is the text to save there in its place.
