# 0030: Each dispatch command in its own file; the merge gate checks mergeability before the owner's Merge; sends to workers report failure

Date: 2026-12-06. Status: accepted. Owner: "Approve" on every round-1 recommendation of the #685 design session (6 Dec 2026). Amends the merge-conflict path of #622/#633.

## Context

PR #680 (#660, the judge) was approved, then its merge failed: #661 (bench) and #664 (should-fix) had each added a name to the same one-line import of 45 modules (`bin/dispatch:101`) and lines to the same usage block. The implementor paid an extra build and verify round. bin/dispatch had 77 commits in 7 days; 122 of their edits were in `main()` and about 56 in the usage text and import line. #613 sat at the merge gate already conflicting until the owner pressed Send back himself (retro PR #616). Separately (#687, retro of #656): one undeliverable message to a worker stops the whole tick; 10 callers of `workers.send` let the error escape.

## Decision

1. **A command is a file.** Each `dispatch` command lives in `dispatcher/commands/<name>.py` with its name, usage lines, arguments and run function. `bin/dispatch` discovers the folder and builds the usage text from it. Every existing command moves there in one PR. The tick (`tick_task`, `tick`) stays in bin/dispatch. Rejected: also turning the tick's steps into ordered hooks (no conflict seen there; order matters and would scatter); keeping commands in bin/dispatch with one import per line (a new command still edits `main()`).
2. **A test guards the shape**, not a symptom: it fails when bin/dispatch defines a command itself, a command module lacks its contract, or two modules claim one name; its message names `dispatcher/commands/<name>.py`. Rejected: the 200-character import-line test (passes after the split whatever happens next).
3. **The tracer tests split by command** as the commands move. Other lists were checked and left: `tests/run_all.py` globs, `loop/scripts/after_merge.py` holds no judge/should-fix/retro list, dispatcher.yaml and the docs are edited by meaning.
4. **Pre-merge check.** On every tick while a PR waits at the merge gate, and before its review page opens, the dispatcher reads GitHub's mergeable state. Conflicting: the PR goes back to its build worker at once (the same hand-back as a failed merge, once per head) and the owner's page says it is being updated, with Merge off until the new head is verified. Not computed yet: look again next tick. The change gate may skip the read when neither the PR head nor main moved. Rejected: a check only when the page opens (pages wait hours), no check (the #680 extra round after the click). Checked by TLC (rule: no Merge click lands on a conflict a tick has already seen; today breaks it in 4 steps, the proposal holds).
5. **Safe send.** Sending to a worker returns delivered or not; all callers use it and do their own fallback (keep the message, retry next tick). A test fails on a plain `workers.send` outside the workers module. Every dry-run stand-in takes the same arguments as the function it replaces (tested). Rejected: a send that never fails silently (hides a lost owner decision); only guarding the tick per task (still drops the message).

## Consequences

- A new command touches only its new file and its own test file.
- One GitHub read per waiting PR per tick (skipped when nothing moved).
- Open PRs that edit bin/dispatch (#663, #669, #670 at the time) merge main and move their commands into the folder; that conflict is theirs, never the owner's.
