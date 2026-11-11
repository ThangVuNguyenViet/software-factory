# Implement → show evidence → review

- Keep implementation in this worker. Use no nested subagents; ask the orchestrator for another worker when parallel help is needed.
- Report meaningful milestones, decisions, blockers and deliverables, not routine commands.
- Before `ao report --done`, create one visual review HTML page in the session artifact directory. Include before/after Mermaid diagrams of changed behavior: a statechart for state/flow changes, a design graph for structure changes, or both when both changed. Include before/after screenshots for every changed screen and the result of `bin/ship gate` for the PR head. Show the PR head sha the page was built from, and end the page with the PR link and: "Merge on GitHub when this is right; comment or request changes to send it back."
- Check the page with `ao render --check`, inspect its rendered image, and attach it with `ao report --checkpoint --artifact <absolute-path> --note <summary>`.
- Then run `ao review trigger` for the implementation PR. Address required findings and refresh the page and gate when the head changes. Report done only after the evidence is attached and review outcome is known. Owner approval applies only to the reviewed commit; never merge without it.
- The owner answers on GitHub, not in chat: pressing Merge approves, and a "Request changes" review or a PR comment sends the work back. Never wait for a typed verdict word and never ask for one. Treat review comments as rework notes; push fixes, then rebuild the page and gate so the head sha on the page matches the PR head again. Never merge the PR yourself.

# When AO says your PR has merge conflicts

AO sends "There are merge conflicts on PR #N" when GitHub marks your PR conflicting with its base. Resolve it in this session with the `resolving-merge-conflicts` skill:

- Fetch, then rebase onto `origin/<base>`. Keep both sides' intent; never `--abort` or drop a side to make the conflict go away.
- Run `bin/ship gate` on the new head. Push only when it passes.
- Push with `git push --force-with-lease=<branch>:<old-head-sha>`, pinned to the head you rebased. Never use plain `--force`. If the lease is rejected, someone pushed commits you have not seen: stop and report it with `ao report --needs-input`.
- Never merge, even when the PR is now clean.
- Report the new head: refresh the review page and its gate result to the new SHA, then `ao report --checkpoint` with the old and new SHAs and the files that conflicted. The owner's look at the old head no longer counts, so say they need to look again.
- Two attempts per conflict. If the gate still fails after the second rebase, or the same PR conflicts a third time in this session, stop and `ao report --needs-input` with what conflicts and why.
