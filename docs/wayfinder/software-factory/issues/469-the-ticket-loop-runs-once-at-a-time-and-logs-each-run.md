Status: ready-for-agent
Type: task
Labels:
Parent: ../map.md
Blocked by: 466
Assignee:

# The Ticket Loop Runs Once At A Time And Logs Each Run

## Why

Owner, 2026-11-05 ("agree"), after the comparison with Archon and the Agent Instruction Protocol (`/mnt/project-files/research/archon-aip-vs-ticket-loop-2026-11-05.md`): keep `loop.yaml` as YAML, harden the runner. Today `run_loop.py` has no lock, so a CI event and a merge that land close together each rewrite `dispatch.json`, and a ticket still `ready-for-agent` is dispatched twice. Every event that finds an empty queue also writes a new `propose` task. Nothing records past runs, and the "empty queue means propose" rule lives in `loop.py:tasks_for`, not in the YAML (the YAML `when:` is prose).

## What changes

- One run at a time: `run_loop.py` takes a file lock (`plans/reports/loop/.lock`); a second event waits for it (Archon `overlap: queue`).
- Dedupe: dispatched ticket numbers are remembered (`plans/reports/loop/dispatched.json`) and not dispatched again until the ticket's status changes or its worktree is gone. A `propose` task is written at most once until the last proposal is answered.
- Run log: each run appends one line to `plans/reports/loop/runs.jsonl` (event, time, steps run, keys added, tasks dispatched, error if any).
- Real conditions: the `agent` steps' `when:` becomes a condition on state that the runner reads (for example `queue_state == 'tickets'` / `queue_state == 'empty'`), replacing the branch in `tasks_for`. The YAML stays the single place the rule lives.

## Acceptance

- [ ] `test_loop.py` covers: two runs started together dispatch a ticket once; two empty-queue events write one `propose`; each run adds one line to `runs.jsonl`; the `when:` conditions decide the tasks.
- [ ] `loop.yaml` has no prose `when:` left on agent steps.
