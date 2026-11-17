# AGENTS.md

<!-- sdlc:begin (managed by software-factory bin/sdlc-sync; edit sdlc/sdlc.json there, never here) -->
## The SDLC every change follows

This repository follows software-factory's one cycle, `sdlc/WORKFLOW.md` in software-factory: on the Mac
`~/Workspace/software-factory/sdlc/WORKFLOW.md` (or `$SOFTWARE_FACTORY`), in a cloud session `/home/user/software-factory/sdlc/WORKFLOW.md`,
else <https://github.com/ThangVuNguyenViet/software-factory/blob/main/sdlc/WORKFLOW.md>. Read it before you start a ticket. Every stage
leaves an artifact that `bin/sdlc-check` reads: ticket, explainer (for an idea), saved research, its map, the grill (for an idea),
stacked PRs, the local gate, the linked ship review page for the head, the terminal ship command, the reviewed head, then the merge and
the loop's startable list. `bin/sdlc-check --gate ready --repo <owner/name> --pr <n>` must pass before a PR is up for review (no PR is ever a draft); the ready gate
and the merge scripts refuse a PR that fails it. This repository's own rules below add to the cycle and never skip a stage.
<!-- sdlc:end -->

This repository's own rules, with what enforces each (`bin/rule-table --check AGENTS.md`, a static ship.json step):

| Rule | Enforced by |
| --- | --- |
| Every PR goes through every stage of `sdlc/sdlc.json` before it is up for review or merges | `bin/sdlc-check` `--gate`, called by `ship/ready-gate.mjs` (`ship/sdlc.mjs`) and `libexec/merge-button`; tested in `tests/test_sdlc_check.py` and `ship/ready-gate.test.mjs` |
| Every repository's AGENTS.md points at `sdlc/WORKFLOW.md` through the managed block, never a copy, and a software-factory merge updates the page for all of them | `bin/sdlc-sync` (`check`, a static ship.json step; `pull`, run by `loop/scripts/after_merge.py`); tested in `tests/test_sdlc_sync.py` and `loop/scripts/test_after_merge.py` |
| Every merge goes through the terminal ship command (`bin/ship merge`, or the project's own shown on the PR) or the Merge button, which run `bin/sdlc-check --gate merge`; an agent never merges directly (`gh pr merge`, `PUT pulls/N/merge`, the MCP merge tool, a push to main) | `bin/merge-guard`, a Claude Code PreToolUse hook (`.claude/settings.json` here, `bin/merge-guard install` for every session on the Mac), and `pi/ao-role-tools/worker-gate.mjs` for Pi; tested in `tests/test_merge_guard.py` and `tests/test_ship_merge.py` |
| Every merge fires the ticket loop's merge event once, for every repository the loop reads, with no AO | `loop/scripts/merge_event.py`, fired by `libexec/ship-merge`, `libexec/merge-button` and `loop/scripts/reactor.py`; `loop/scripts/on_github.py` runs the loop once per merge and posts nothing on GitHub (owner, 2026-11-14); tested in `tests/test_merge_event.py` |
| No PR is ever a draft (owner, 2026-11-15): open PRs ready, the ready gate marks any draft ready and only comments what is missing, nothing converts a PR to draft | `ship/ready-gate.mjs` (run on every push by `libexec/local-ci on-push`), tested in `ship/ready-gate.test.mjs`; `libexec/merge-button` and `libexec/ship-merge` mark a leftover draft ready before merging |
| The terminal ship command always merges (owner, 2026-11-14, #172): a PR whose base moved gets the base merged in by script, a real conflict goes to one bounded resolver agent, the local gate runs on the new head, and the PR names the reviewed and merged commits for review after | `libexec/ship-merge` (`Update`); tested in `tests/test_ship_merge.py` against real git |
| No count of gates (owner, 2026-11-17, sf#223): the gate at the front of the machine queue starts beside running gates while the Mac's free memory, less what they may still grow into, holds its measured peak plus a floor, and the load per core is under the limit; critical memory pressure never forces one in beside a running gate | `bin/shipgate.py` (`room`, `machine_gate.wait_for_turn`), `libexec/gate-census` (fails on OUTSIDE runs, never on a count); tested in `tests/test_ship_queue.py` (`GateRoom`) and `tests/test_gate_run.py` |
| Start every session at once; the Mac queues them (owner, 2026-11-14, sf#197): no one-at-a-time rule, each new session waits in the start queue until memory, swap, disk and the session caps allow, at least 10 s after the start before it | `bin/capacity session-start`, the SessionStart hook `bin/factory-setup --mac` installs (`bin/capacity install`), and `loop/scripts/launch.py` (`through_queue`), which run `bin/capacity wait` (`bin/startqueue.py`); tested in `tests/test_capacity_queue.py` and `loop/scripts/test_loop.py` |
| Every line of a client's brief is a ledger row, and only the owner parks one: a parked row names who decided, when and a link (owner, 2026-11-15, sf#204) | `bin/brief-ledger check`, tested in `tests/test_brief_ledger.py` |
| A ticket about a client use case with a brief ledger names the lines it covers (`Covers:`) and quotes each in Accepted when, and `start <n>` shows the lines no open ticket covers (sf#205) | the `trace` stage of `sdlc/sdlc.json`, checked by `bin/sdlc-check --gate start`, tested in `tests/test_sdlc_check.py`; `loop/scripts/run_loop.py` (`left_out`), tested in `loop/scripts/test_eligibility.py` |
| A stated gap (a bullet under Not done, Still missing or Not done here) and a `STUB(<row>)` in code link an open ticket, and a review page in a repository with a brief ledger shows Brief coverage with every STUB in red (sf#206) | the `gaps` stage of `sdlc/sdlc.json`, checked by `bin/sdlc-check --gate ready` and `--gate merge`, tested in `tests/test_sdlc_check.py`; `review/review-page.mjs` (`coverageFromArgs`) and `ship/publish-review.mjs` (`pageProblem`), tested in `review/review-page.test.mjs` and `ship/publish-review.test.mjs` |
