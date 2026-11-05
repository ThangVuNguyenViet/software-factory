Status: in-review (built on branch claude/loop-reads-software-factory, hackathon PR 375)
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Loop Runs On A Bare Mac And Counts Only Its Own Worktrees

## Why

Audit, 2026-11-05: even after 473 the loop starts nothing, because of two defects outside 469's scope (both in hackathon's `.claude/skills/ticket-loop/scripts/loop.py` today):

1. `run_loop.py` crashes on the owner's Mac: `loop.py` does `import yaml`, and the system `python3` has no PyYAML.
2. `sweep()` sets `room = max(0, MAX_ACTIVE - active)` where `active = live_worktrees()` counts every git worktree of the checkout (about 40 on the Mac, most left by finished or other work). With `MAX_ACTIVE = 3`, room is always 0, so nothing is ever queued.

## What changes

- The runner needs no package the system Python lacks: run it with `uv run --with pyyaml` (uv is already installed for `aip`), or read the YAML with a dependency-free loader. Pick the one that keeps `python3 run_loop.py` working from a hook.
- `active` counts only worktrees the loop itself started and that are still live: ones it recorded in its dispatch state (or whose branch matches a ticket it dispatched) and whose ticket is not `resolved`/`wontfix` and has no merged PR. Unrelated or stale worktrees do not use up room.

## Acceptance

- [ ] `python3 .claude/skills/ticket-loop/scripts/run_loop.py --event merge` runs on a Mac with no PyYAML installed.
- [ ] `test_loop.py` covers: 40 unrelated worktrees leave room at `MAX_ACTIVE`; 3 live loop-started worktrees leave room at 0; a loop worktree whose ticket resolved frees its slot.
- [ ] Natural to build inside 473 since it is in the same file; if so, 473's PR resolves this ticket too.
