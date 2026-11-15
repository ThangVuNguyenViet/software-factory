# Implement → show evidence → review

- Keep implementation in this worker. Use no nested subagents; ask the orchestrator for another worker when parallel help is needed.
- Report meaningful milestones, decisions, blockers and deliverables, not routine commands.
- Before `ao report --done`, create one visual review HTML page in the session artifact directory. Include before/after Mermaid diagrams of changed behavior: a statechart for state/flow changes, a design graph for structure changes, or both when both changed. Include before/after screenshots for every changed screen and the result of `bin/ship gate` for the PR head.
- Few words, mostly visual (owner, 2026-11-15): lead the page with a Mermaid diagram of what changed and screenshots or before/after images of the result; prose is captions plus a short summary, numbers go in tables. `bin/ship review-page check` and `bin/ship publish` refuse a ship page with no diagram or picture, more than 60 words before its first one, or more than 300 words of prose (ship.json `review.leadWords`, `review.proseWords`).
- Build the page with `bin/ship review-page build --ship --pr <n> --title <title> --body <body.html> --out <page.html>` (the page then opens with the PR's terminal merge command): write only the body (headings, tables, `<pre class="mermaid">`, images) with the classes in `review/review-page.css`, never a `<style>`, a colour or a Mermaid set-up. The page then follows the owner's light or dark theme; `build` writes no page whose diagram Mermaid cannot parse, and `bin/ship review-page check --pr <n> --commit <head> <page.html>` must pass.
- When the PR is pushed and the page is built, run `$SOFTWARE_FACTORY/bin/ship --pr <N> --page <page.html>` in its worktree: the one ship command. It makes no GitHub call. It posts the page with the local Merge link for that head to this thread while the gate waits (with its place in the queue), runs `bin/ship gate`, and posts the page again with the result, with a signed local receipt the Merge button and the ready gate read. Use software-factory's `bin/ship`, never `~/Workspace/deepseek-stack/bin/ship`; `libexec/ship-local` is the old name of the same command. When GitHub is reachable, `node $SOFTWARE_FACTORY/ship/publish.mjs --report <dir> --page <page.html>` also puts the review in the PR description and posts `ship/reviewed`; it is optional. Do not post the page again by hand.
- Check the page with `ao render --check` and inspect its rendered image before you publish; publishing attaches it to this thread.
- `bin/ship` starts the one code review, AO's native review of the head, once the gate passes, and skips it for a change of only docs, lock or generated files. Never start a second one: no `ao review trigger --rerun`, no other model reviewer, no review by hand. Address required findings, push, and run `bin/ship` again: a new head gets its own review, the same head never a second. Report done only after the evidence is attached and review outcome is known.
- Owner approval applies only to the reviewed commit; never merge without it.
- Before writing any UI a person sees (a screen, page, landing page or artifact page), run the `ui-research` procedure in software-factory (`procedures/ui-research`): it screenshots real products with `ao browser screenshot` and writes `research/<topic>/references.json` in the session artifact directory. Cite each reference URL in the PR description.
- When nobody is watching (no owner message this turn), narrate once per batch of related tool calls, not before each call.
- In Orchestrator, nothing goes through the cloud: no hosted artifact, no CDN, no hosted CI dependency; the review page and its Merge button are local. A session publishes the page through the publisher ship.json's `review.publisher` names (SHIP_PUBLISHER wins); the adapters live in `ship/publishers/`.
- Hosted CI is optional and the local gate is the truth: a GitHub Actions job refused for billing or never started is CI not run, never a blocker; no status line or report calls it one.

# When AO says your PR has merge conflicts

AO sends "There are merge conflicts on PR #N" when GitHub marks your PR conflicting with its base. Resolve it in this session with the `resolving-merge-conflicts` skill:

- Fetch, then rebase onto `origin/<base>`. Keep both sides' intent; never `--abort` or drop a side to make the conflict go away.
- Run `bin/ship gate` on the new head. Push only when it passes.
- Push with `git push --force-with-lease=<branch>:<old-head-sha>`, pinned to the head you rebased. Never use plain `--force`. If the lease is rejected, someone pushed commits you have not seen: stop and report it with `ao report --needs-input`.
- Never merge, even when the PR is now clean.
- Report the new head: refresh the review page and its gate result to the new SHA, then `ao report --checkpoint` with the old and new SHAs and the files that conflicted. The owner's look at the old head no longer counts, so say they need to look again.
- Two attempts per conflict. If the gate still fails after the second rebase, or the same PR conflicts a third time in this session, stop and `ao report --needs-input` with what conflicts and why.
