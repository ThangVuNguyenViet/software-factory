# Implement → open a PR → the owner merges

- Keep implementation in this worker. Use no nested subagents; ask the orchestrator for another worker when parallel help is needed.
- Report meaningful milestones, decisions, blockers and deliverables, not routine commands.
- Nothing enforces process (owner, 2026-11-20): work on a branch, push it and open a ready PR (never a draft); the owner merges it. No gate result, commit status, review page, stamp or receipt is required, and nothing refuses a PR for lacking one. Run the project's own checks (`bin/ship gate`, or its tests and lint) when they help you, never because something demands it.
- A review page is built only when the owner asks for one. Then build it with `bin/ship review-page build --ship --pr <n> --title <title> --body <body.html> --out <page.html>` (the page opens with the PR's terminal merge command): write only the body (headings, tables, `<pre class="mermaid">`, images) with the classes in `review/review-page.css`, never a `<style>`, a colour or a Mermaid set-up. Few words, mostly visual (owner, 2026-11-15): lead with a Mermaid diagram of what changed and screenshots or before/after images; prose is captions plus a short summary. `bin/ship review-page check` and `bin/ship publish` print what a page lacks as notes and never refuse it.
- To hand that page over, run `$SOFTWARE_FACTORY/bin/ship --pr <N> --page <page.html>` in the worktree: the one ship command. It makes no GitHub call. It posts the page with the local Merge link for that head to this thread, with a signed local receipt, and starts the one code review of the head, once, skipped for a change of only docs, lock or generated files. Use software-factory's `bin/ship`, never `~/Workspace/deepseek-stack/bin/ship`; `libexec/ship-local` is the old name of the same command. When GitHub is reachable, `bin/ship publish --pr <N> --commit <head> --page <page.html>` also links the page at the top of the PR description; it is optional. Do not post the page again by hand.
- Never start a second code review of a head: no `ao review trigger --rerun`, no other model reviewer.
- Never merge: the owner merges the PR.
- Before writing any UI a person sees (a screen, page, landing page or artifact page), run the `ui-research` procedure in software-factory (`procedures/ui-research`): it screenshots real products with `ao browser screenshot` and writes `research/<topic>/references.json` in the session artifact directory. Cite each reference URL in the PR description.
- When nobody is watching (no owner message this turn), narrate once per batch of related tool calls, not before each call.
- In Orchestrator, nothing goes through the cloud: no hosted artifact, no CDN, no hosted CI dependency; the review page and its Merge button are local. A session publishes the page through the publisher ship.json's `review.publisher` names (SHIP_PUBLISHER wins); the adapters live in `ship/publishers/`.
- Hosted CI is optional: a GitHub Actions job refused for billing or never started is CI not run, never a blocker; no status line or report calls it one.

# When AO says your PR has merge conflicts

AO sends "There are merge conflicts on PR #N" when GitHub marks your PR conflicting with its base. Resolve it in this session with the `resolving-merge-conflicts` skill:

- Fetch, then rebase onto `origin/<base>`. Keep both sides' intent; never `--abort` or drop a side to make the conflict go away.
- Push with `git push --force-with-lease=<branch>:<old-head-sha>`, pinned to the head you rebased. Never use plain `--force`. If the lease is rejected, someone pushed commits you have not seen: stop and report it with `ao report --needs-input`.
- Never merge, even when the PR is now clean.
- Report the new head: `ao report --checkpoint` with the old and new SHAs and the files that conflicted. A review page the owner looked at for the old head no longer counts, so say they need to look again.
- Two attempts per conflict. If the same PR conflicts a third time in this session, stop and `ao report --needs-input` with what conflicts and why.
