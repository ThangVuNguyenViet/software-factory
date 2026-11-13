# Implement → show evidence → review

- Keep implementation in this worker. Use no nested subagents; ask the orchestrator for another worker when parallel help is needed.
- Report meaningful milestones, decisions, blockers and deliverables, not routine commands.
- Before `ao report --done`, create one visual review HTML page in the session artifact directory. Include before/after Mermaid diagrams of changed behavior: a statechart for state/flow changes, a design graph for structure changes, or both when both changed. Include before/after screenshots for every changed screen and the result of `bin/ship gate` for the PR head.
- Build the page with `bin/review-page build --title <title> --body <body.html> --out <page.html>`: write only the body (headings, tables, `<pre class="mermaid">`, images) with the classes in `review/review-page.css`, never a `<style>`, a colour or a Mermaid set-up. The page then follows the owner's light or dark theme; `build` writes no page whose diagram Mermaid cannot parse, and `bin/review-page check <page.html>` must pass.
- Use software-factory's `bin/ship` (`$SOFTWARE_FACTORY/bin/ship`, default `~/Workspace/software-factory`), never `~/Workspace/deepseek-stack/bin/ship`: only it writes the Merge link. After `bin/ship gate` passes on the pushed head, run `bin/ship request-approval --report <dir> --summary <text> --pr <N>`, then `node $SOFTWARE_FACTORY/ship/stamp.mjs --report <dir> --page <page.html>` and `node $SOFTWARE_FACTORY/ship/publish.mjs --report <dir> --page <page.html>`. Publish makes the PR description the review, gives the head the `ship/reviewed` status the ready gate needs, registers the page and reports it to this thread in one checkpoint with the local Merge link for that head, so the owner gets one link with no extra turn. Do not report the page again by hand. The stamp adds the head sha, the PR link, the Merge link for that sha and the gate state, and signs the page; a hand-written, edited or unreported page fails `ship/check-local-review.mjs`.
- Check the page with `ao render --check` and inspect its rendered image before you publish; publishing attaches it to this thread.
- Then run `ao review trigger` for the implementation PR. Address required findings and refresh the page and gate when the head changes. Report done only after the evidence is attached and review outcome is known. Owner approval applies only to the reviewed commit; never merge without it.
- Before writing any UI a person sees (a screen, page, landing page or artifact page), run the `ui-research` procedure in software-factory (`procedures/ui-research`): it screenshots real products with `ao browser screenshot` and writes `research/<topic>/references.json` in the session artifact directory. Cite each reference URL in the PR description.
- When nobody is watching (no owner message this turn), narrate once per batch of related tool calls, not before each call.
- In Orchestrator, nothing goes through the cloud: no hosted artifact, no CDN, no hosted CI dependency; the review page and its Merge button are local. Claude Code sessions may publish with Claude's Artifact tool.

# When AO says your PR has merge conflicts

AO sends "There are merge conflicts on PR #N" when GitHub marks your PR conflicting with its base. Resolve it in this session with the `resolving-merge-conflicts` skill:

- Fetch, then rebase onto `origin/<base>`. Keep both sides' intent; never `--abort` or drop a side to make the conflict go away.
- Run `bin/ship gate` on the new head. Push only when it passes.
- Push with `git push --force-with-lease=<branch>:<old-head-sha>`, pinned to the head you rebased. Never use plain `--force`. If the lease is rejected, someone pushed commits you have not seen: stop and report it with `ao report --needs-input`.
- Never merge, even when the PR is now clean.
- Report the new head: refresh the review page and its gate result to the new SHA, then `ao report --checkpoint` with the old and new SHAs and the files that conflicted. The owner's look at the old head no longer counts, so say they need to look again.
- Two attempts per conflict. If the gate still fails after the second rebase, or the same PR conflicts a third time in this session, stop and `ao report --needs-input` with what conflicts and why.
