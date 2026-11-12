# Owner rules and what enforces them

Every rule in [orchestrator-rules.md](orchestrator-rules.md) and [worker-rules.md](worker-rules.md), the standing instructions
`bin/factory-setup` installs in every project, paired with the code that stops an agent from breaking it and the test that fails when
that code is removed. `ship.json` runs `bin/rule-table --strict ao/owner-rules.md` as a static step, so the gate fails when:

- a row says `none`. A rule not enforced yet is written `none until YYYY-MM-DD: <reason>`, at most 30 days ahead, and fails on that date;
- an enforcer or its test no longer exists, or the test no longer mentions the enforcer's file.

A new rule in either rules file gets its row here in the same change (`tests/test_owner_rules.py` fails otherwise).

| Rule | Enforced by | Tested by |
| --- | --- | --- |
| O5 The orchestrator delegates all implementation through `ao spawn`; it never edits files or runs project tests | `../pi/ao-role-tools/policy.mjs` (tool_call guard: read tools and read-only bash only) | `../pi/ao-role-tools/policy.test.mjs` |
| O1 Before designing, research what similar products ship and cite a source for each adopted pattern | none until 2026-12-12: the UI half becomes the worker gate's references.json (ui-research PR); no check reads a non-UI design yet | |
| O2 UI patterns: gather screenshot references with `ao browser screenshot` and show them to the owner before choosing a direction | none until 2026-12-12: the worker gate and procedures/ui-research land in the next PRs of this stack | |
| O3 Ambiguous requirements go through `batch-grill-me`, with UI options as `ao render` mockups | none until 2026-12-12: needs an owner decision on what marks a requirement ambiguous before a check can read it | |
| O4 `wayfinder` only for work too large for one session; research-discovered scope needs the owner's approval | none until 2026-12-12: needs an owner decision on the approval record a check would read | |
| O6 Spawn Pi sessions without `--mode tui` | none until 2026-12-12: the orchestrator's bash policy refuses `--mode tui` in the worker-gate PR of this stack | |
| W1 Workers use no nested subagents | none until 2026-12-12: the worker gate refuses subagent tools in the worker-gate PR of this stack | |
| W2 Workers report milestones, decisions, blockers and deliverables, not routine commands | none until 2026-12-12: what counts as routine is judgement; a report-count lint needs AO's report log | |
| W3 Before `ao report --done`, a review page with before/after diagrams, screenshots and the gate result for the PR head | none until 2026-12-12: the worker gate refuses `ao report --done` without a page for the head in the worker-gate PR; software-factory-35 adds the page check to ship | |
| W4 Check the page with `ao render --check` and attach it with `ao report --checkpoint --artifact` | none until 2026-12-12: AO keeps no record of a render check that a hook could read | |
| W5 Never merge without the owner's approval of that commit | none until 2026-12-12: the worker gate refuses merge commands in the worker-gate PR of this stack; `../bin/ship` already merges only an approved head | |
| C1 Resolve a merge conflict by rebasing and keeping both sides; never `--abort` | none until 2026-12-12: owner decision needed, since refusing `git rebase --abort` can strand a worker mid-rebase | |
| C2 Run `bin/ship gate` on the rebased head before pushing it | none until 2026-12-12: a pre-push check on the gate's commit is software-factory-33's bin/pr-ready | |
| C3 Push a rebase only with `--force-with-lease=<branch>:<old-head-sha>`, never plain `--force` | none until 2026-12-12: the worker gate refuses unpinned force pushes in the worker-gate PR of this stack | |
| C4 Never merge a rebased PR, even when it is now clean | none until 2026-12-12: the worker gate refuses merge commands in the worker-gate PR of this stack | |
| C5 After a conflict, report the old and new SHAs and the conflicted files; the owner must look again | none until 2026-12-12: the review page's head check (software-factory-35) covers the page, not the report text | |
| C6 Two attempts per conflict, then `ao report --needs-input` | none until 2026-12-12: needs a per-PR attempt counter that AO does not keep | |
