# AGENTS.md

<!-- sdlc:begin (managed by software-factory bin/sdlc-sync; edit sdlc/sdlc.json there, never here) -->
## The SDLC every change follows

This repository follows software-factory's one cycle, `sdlc/WORKFLOW.md` in software-factory: on the Mac
`~/Workspace/software-factory/sdlc/WORKFLOW.md` (or `$SOFTWARE_FACTORY`), in a cloud session `/home/user/software-factory/sdlc/WORKFLOW.md`,
else <https://github.com/ThangVuNguyenViet/software-factory/blob/main/sdlc/WORKFLOW.md>. Read it before you start a ticket. Every stage
leaves an artifact that `bin/sdlc-check` reads: ticket, explainer (for an idea), saved research, its map, the grill (for an idea),
stacked PRs, the local gate, the linked ship review page for the head, the terminal ship command, the reviewed head, then the merge and
the loop's startable list. `bin/sdlc-check --gate ready --repo <owner/name> --pr <n>` must pass before a PR leaves draft; the ready gate
and the merge scripts refuse a PR that fails it. This repository's own rules below add to the cycle and never skip a stage.
<!-- sdlc:end -->

This repository's own rules, with what enforces each (`bin/rule-table --check AGENTS.md`, a static ship.json step):

| Rule | Enforced by |
| --- | --- |
| Every PR goes through every stage of `sdlc/sdlc.json` before it leaves draft or merges | `bin/sdlc-check` `--gate`, called by `ship/ready-gate.mjs` (`ship/sdlc.mjs`) and `bin/merge-button`; tested in `tests/test_sdlc_check.py` and `ship/ready-gate.test.mjs` |
| Every repository's AGENTS.md points at `sdlc/WORKFLOW.md` through the managed block, never a copy, and a software-factory merge updates the page for all of them | `bin/sdlc-sync` (`check`, a static ship.json step; `pull`, run by `loop/scripts/after_merge.py`); tested in `tests/test_sdlc_sync.py` and `loop/scripts/test_after_merge.py` |
