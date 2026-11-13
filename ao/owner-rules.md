# Owner rules and what enforces them

Every rule in [orchestrator-rules.md](orchestrator-rules.md) and [worker-rules.md](worker-rules.md), the standing instructions
`bin/factory-setup` installs in every project, paired with the code that stops an agent from breaking it and the test that fails when
that code is removed. `ship.json` runs `bin/rule-table --strict ao/owner-rules.md` as a static step, so the gate fails when:

- a row says `none`. A rule not enforced yet is written `none until YYYY-MM-DD: <reason>`, at most 30 days ahead, and fails on that date;
- an enforcer or its test no longer exists, or the test no longer mentions the enforcer's file.

These rules reach a project only through its AO config: `../bin/factory-setup` writes them, from software-factory's main, into each project's inline rules, every software-factory merge re-syncs them, and `bin/factory-setup --check` fails for a project that lacks them, holds a stale or copied version, or lacks the ready gate (`../tests/test_factory_setup.py`).

A new rule in either rules file gets its row here in the same change (`tests/test_owner_rules.py` fails otherwise).

| Rule | Enforced by | Tested by |
| --- | --- | --- |
| O5 The orchestrator delegates all implementation through `ao spawn`; it never edits files or runs project tests | `../pi/ao-role-tools/policy.mjs` (tool_call guard: read tools and read-only bash only) | `../pi/ao-role-tools/policy.test.mjs` |
| O1 Before designing, research what similar products ship and cite a source for each adopted pattern | none until 2026-12-12: the UI half is O2's gate; no check can read a non-UI design yet | |
| O2 UI patterns: gather screenshot references with `ao browser screenshot` and show them to the owner before choosing a direction | `../pi/ao-role-tools/worker-gate.mjs` refuses a worker's write of UI (ship.json ui.globs, or an artifact-folder page without the explainer/review-page marker) until research/<topic>/references.json holds 3 studied references, and never gates viewing a built file (ao preview, ao render, ao artifact add, ao report --artifact); `../pi/ao-role-tools/ui-references.mjs` (run as bin/ui-references) fails a UI PR without them cited | `../pi/ao-role-tools/worker-gate.test.mjs`, `../pi/ao-role-tools/ui-references.test.mjs` |
| O3 Ambiguous requirements go through `batch-grill-me`, with UI options as `ao render` mockups | none until 2026-12-12: needs an owner decision on what marks a requirement ambiguous before a check can read it | |
| O4 `wayfinder` only for work too large for one session; research-discovered scope needs the owner's approval | none until 2026-12-12: needs an owner decision on the approval record a check would read | |
| O6 Spawn Pi sessions without `--mode tui` | `../pi/ao-role-tools/policy.mjs` refuses `ao spawn --mode tui` | `../pi/ao-role-tools/worker-gate.test.mjs` |
| O7 Read a PR's state from `factory-status` before acting on it; a STALE row is read again | `../bin/factory-status` (one REST read of every project's PRs; rows older than 120 s say STALE); `../pi/ao-role-tools/policy.mjs` allows it as the orchestrator's read command; `../bin/factory-setup` --check fails a project it cannot read | `../tests/test_factory_status.py`, `../pi/ao-role-tools/policy.test.mjs`, `../tests/test_factory_setup.py` |
| W1 Workers use no nested subagents | `../pi/ao-role-tools/worker-gate.mjs` refuses subagent tools | `../pi/ao-role-tools/worker-gate.test.mjs` |
| W2 Workers report milestones, decisions, blockers and deliverables, not routine commands | none until 2026-12-12: what counts as routine is judgement; a report-count lint needs AO's report log | |
| W3 Before `ao report --done`, a review page with before/after diagrams, screenshots and the gate result for the PR head | `../ship/check-local-review.mjs` sends a ready PR without a stamped page for its head back to draft | `../ship/check-local-review.test.mjs` |
| W4 Run `bin/ship-local` at the end (software-factory's `bin/ship`, never deepseek-stack's): page and Merge link posted to the thread before and after the gate, with a signed local receipt | `../bin/ship-local` writes the receipt and posts the page; `../ship/check-local-review.mjs` and `../ship/ready-gate.mjs` accept that receipt and send a PR without it, or with a hand-written, edited or unreported page, back to draft | `../tests/test_ship_local.py`, `../ship/check-local-review.test.mjs`, `../ship/ready-gate.test.mjs` |
| W5 Check the page with `ao render --check` before publishing; publishing attaches it to the thread | none until 2026-12-12: AO keeps no record of a render check that a hook could read (the attach half is W4's `../ship/publish.mjs`) | |
| W6 Never merge without the owner's approval of that commit | `../pi/ao-role-tools/worker-gate.mjs` refuses `gh pr merge`, `ao pr merge`, the merge API and pushes to main | `../pi/ao-role-tools/worker-gate.test.mjs` |
| W7 Before writing UI, run the ui-research procedure and cite each reference in the PR | `../pi/ao-role-tools/worker-gate.mjs` refuses UI files until research/<topic>/references.json is complete; `../pi/ao-role-tools/ui-references.mjs` fails the PR without the citations; `../loop/scripts/launch.py` starts a UI ticket with the procedure | `../pi/ao-role-tools/worker-gate.test.mjs`, `../tests/test_ui_research.py` |
| W8 Build the review page with `bin/review-page build` from a body only, in the shared theme, with Mermaid that parses | `../review/review-page.mjs` (`check` fails a page with its own colours or Mermaid set-up; `build` refuses a diagram that does not parse), run by ship.json | `../review/review-page.test.mjs` |
| W9 When nobody is watching (no owner message this turn), narrate once per batch of related tool calls, not before each call | none until 2026-12-13: no check can tell a watched turn from an unattended one or read per-call narration; output tokens per call in AO's usage data is the measure to watch | |
| W10 In Orchestrator, nothing goes through the cloud: no hosted artifact, no CDN, no hosted CI dependency; the review page and its Merge button are local. Claude Code sessions may publish with Claude's Artifact tool | none until 2026-12-13: the enforcer is item 14's gate test that a built review page has no `https://` script or style source, in a separate PR not yet merged | |
| C1 Resolve a merge conflict by rebasing and keeping both sides; never `--abort` | none until 2026-12-12: owner decision needed, since refusing `git rebase --abort` can strand a worker mid-rebase | |
| C2 Run `bin/ship gate` on the rebased head before pushing it | none until 2026-12-12: a pre-push check on the gate's commit is software-factory-33's bin/pr-ready | |
| C3 Push a rebase only with `--force-with-lease=<branch>:<old-head-sha>`, never plain `--force` | `../pi/ao-role-tools/worker-gate.mjs` refuses --force, -f, +refspec and an unpinned lease | `../pi/ao-role-tools/worker-gate.test.mjs` |
| C4 Never merge a rebased PR, even when it is now clean | `../pi/ao-role-tools/worker-gate.mjs` refuses merge commands | `../pi/ao-role-tools/worker-gate.test.mjs` |
| C5 After a conflict, report the old and new SHAs and the conflicted files; the owner must look again | none until 2026-12-12: the review page's head check (software-factory-35) covers the page, not the report text | |
| C6 Two attempts per conflict, then `ao report --needs-input` | none until 2026-12-12: needs a per-PR attempt counter that AO does not keep | |
