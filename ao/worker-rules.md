# Implement → show evidence → review

- Keep implementation in this worker. Use no nested subagents; ask the orchestrator for another worker when parallel help is needed.
- Report meaningful milestones, decisions, blockers and deliverables, not routine commands.
- Before `ao report --done`, create one visual review HTML page in the session artifact directory. Include before/after Mermaid diagrams of changed behavior: a statechart for state/flow changes, a design graph for structure changes, or both when both changed. Include before/after screenshots for every changed screen and the result of `bin/ship gate` for the PR head.
- Check the page with `ao render --check`, inspect its rendered image, and attach it with `ao report --checkpoint --artifact <absolute-path> --note <summary>`.
- Then run `ao review trigger` for the implementation PR. Address required findings and refresh the page and gate when the head changes. Report done only after the evidence is attached and review outcome is known. Owner approval applies only to the reviewed commit; never merge without it.
