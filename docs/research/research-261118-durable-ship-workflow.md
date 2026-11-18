# A durable ship run on the Mac: which engine

Date: 2026-11-18. Ticket: https://github.com/ThangVuNguyenViet/software-factory/issues/232. Scope: the ship procedure, then the ticket loop and
the merge path, as local CLI procedures on the owner's Mac (Python and Node scripts, no server to run). Recommendations are marked **ours**.

## Summary

- **Pick DBOS Transact for Python (`dbos==3.6.0`, MIT) with a SQLite system database at `~/.dsh/state/durable/runs.sqlite`, run by one
  resident launchd agent.** It is the engine hackathon already chose for CareHub (ADR-0004), it needs no server, its SQLite mode is a
  file, and a probe on this Mac (below) showed what the issue asks for: after `kill -9` mid-step, a relaunched process skipped the step
  that had finished and reran only the one that was cut off. **Ours.**
- **No server-less engine resumes by itself.** DBOS: "each time you restart your application's process, DBOS recovers all workflows
  that were executing before the restart". Pi Durable: "a new process opens the same storage, finds the unfinished tasks". Absurd:
  workers pull. Something must start that process after a reboot or an app restart; on a Mac that is launchd (`RunAtLoad`,
  `KeepAlive`), which this repository already uses for the reactor, the Merge button and the worktree sweep (`bin/*.plist`).
- **What we have today is not durable per step.** The ship procedure is hackathon's AIP skill `ship-review`, driven by
  `bin/skill-run` over `aip` 0.7.0. A probe (below) killed `aip run` in its second script step: no run file existed, so the run id and
  the finished first step were lost and a restart began again from step one. aip writes its run file only at a pause.
- **One engine fits all three, but only the ship run needs it now.** The merge command and the loop's merge reaction are already
  idempotent, and the reactor's sweep, which launchd keeps running, recovers a lost merge event. The remaining gap is that nothing reruns
  an interrupted `ship merge` by itself. Closing it means a workflow on the same worker, proposed as its own ticket (section 5). **Ours.**

## 1. The use

A ship run is a sequence of script steps (prepare, capture, gate, page, publish-check, on-pr, publish) with model steps between them
(review, graphs, UI review) and an owner step at the end (ask). It runs minutes to hours (the gate waits in the machine queue). It must:

1. record each finished step and resume at the first unfinished one after an app restart, a crash or a reboot, with no one asking;
2. never repeat a finished step for the same commit;
3. wait on model steps, and on the owner, without dying with the agent session that started it.

Constraints: one Mac, no server to operate, Python 3.9 system interpreter (uv-managed newer ones are available, as `loop/` already
uses), the owner reads everything through the coordinator, and the workflow must stay harness-agnostic (Claude Code, AO, Pi).

## 2. The candidates, checked against this use

Hackathon's comparison of ten engines (`hackathon/docs/research/2026-10-23-human-near-the-loop-staff-coordination.md`, section 4)
was for a Postgres-backed service. Re-read for a local CLI:

| Engine | State for a local run | Process to keep running | Resumes after reboot | Wait for outside input | Fit here |
| --- | --- | --- | --- | --- | --- |
| aip 0.7.0 run files (today) | JSON file, written only at a pause (probe) | none | no: nothing restarts it, and a mid-run kill loses the run | pause + `aip resume` | baseline; not durable per step |
| **DBOS Transact Python** | SQLite file (`sqlite:///path`), "by default, DBOS uses SQLite" [1] | our worker, under launchd | yes, at process start [2] | `DBOS.recv` / `send`, also from `DBOSClient` [3][4] | **chosen** |
| DBOS Transact TypeScript | Postgres (ADR-0004 use) | our worker | yes | same | Postgres is a server; our ship code is Python |
| Pi Durable (Earendil) | SQLite or JSONL, "one process owns a storage" [5] | our worker | yes, on `resume()` [5] | not documented for outside events | an agent harness, experimental; it would replace the agent, not run scripts |
| Absurd (Earendil) | Postgres only [6] | worker + Postgres | yes | events | needs Postgres |
| Temporal | dev server with `--db-filename` (SQLite) [7] | Temporal server + worker | yes | signals | a server; "not intended for production use" in dev mode [7] |
| Restate | its own log on disk [8] | Restate server + service | yes | awakeables | a server (BSL) |
| Inngest | dev server (SQLite) | server + HTTP endpoint | yes | `waitForEvent` | a server and an HTTP endpoint (SSPL) |
| LangGraph / ADK / OpenAI Agents / Vercel Workflow | checkpointer or framework runtime | varies | per framework | interrupts | built for agent graphs or web apps, not script steps (hackathon section 2) |

DBOS is the only one that keeps state in a file we own, runs inside our own process and has the outside-input wait. Its documentation
calls the SQLite mode one for "prototyping and testing" because "a SQLite database is just a file on disk, it can't be used in a
distributed setting" [1]. One Mac with one worker is that setting's opposite, so the warning does not apply. **Ours.**

## 3. Probes on this Mac (2026-11-18, dbos 3.6.0, Python 3.11 via uv)

1. **Crash mid-step.** A workflow `gate (1 s) → capture (6 s) → recv('ui-review') → page`, enqueued from a separate process with
   `DBOSClient.enqueue` under workflow id `repo#1@abc`. `kill -9` of the worker during `capture`. Status after the kill: `PENDING`, one
   step recorded (`gate`). A new worker logged "Recovering 1 workflows from application version 1", ran `capture` again (not `gate`),
   waited at `recv`, took a `DBOSClient.send` from a third process, ran `page` and ended `SUCCESS`. Enqueuing the same id twice returned
   the one workflow: the id is the idempotency key [3].
2. **Unpinned application version.** With no `application_version`, DBOS derives one from a hash of the workflow source. After a code
   edit, the relaunched worker said "No workflows to recover from application version e34d…" and the pending run stayed `PENDING`
   forever. **The worker must pin `application_version`** and change it only when the workflow's order of steps changes.
3. **aip mid-run kill.** A three-script procedure run with `aip run`, killed in its second script: no run file in `AIP_HOME/runs`, so
   there was no run id to resume, and a new run reran step one.

## 4. Design (ours)

- `libexec/durable-run` (reached as `bin/ship durable ...` after #231 merges, and from `bin/skill-run --durable`): a DBOS app.
  `worker` recovers and runs procedures; `start` enqueues one run and prints its pause like `skill-run`; `answer` sends a pause its
  answer; `status` lists runs and what each waits on; `install` writes and loads the launchd agent.
- **One AIP procedure run is one DBOS workflow**, interpreting the procedure by AIP's runtime contract (`aip_spec` runtime 0.6a1):
  each `execution` step is a DBOS step that runs the script from its folder with `AIP_WORKDIR`, one JSON object on stdin
  (`state`, `assets`, `expects`) and one on stdout. A router is pure code. A `client_task` or `decision` publishes its rendered task as
  an event and waits on `recv`; a step named in `agent_steps` first runs a headless agent as a step (the reviewer that did not build the
  change, for the UI review), and only waits when that fails. A failed script waits for a retry instead of failing the run, as
  `aip resume` with no input does.
- **Workflow id** = skill, worktree, HEAD commit and start input, hashed: a second start for the same commit returns the same run, and
  never reruns a finished step.
- **Application version** pinned in code; the worker restarts (launchd `kickstart -k`) after a software-factory merge.
- The ticket loop and the merge path: section 5.

## 5. The ticket loop and the merge path

Read on main (2026-11-18), both already recover from a lost run by being idempotent:

- `libexec/ship-merge` (the terminal ship command): a PR that is already merged "only gets its loop event", and the merge is one REST
  call pinned to the head. Running the command again after a crash finishes the job and merges nothing twice. What it lacks is
  something that runs it again by itself. A merge cut off mid-conflict-resolution or mid-gate stays unmerged until the owner runs the
  command again.
- The merge event (`loop/scripts/merge_event.py`) and the loop (`on_github.py`): the reactor, already under launchd, "finds the merge
  in its sweep, for a merge made any other way", and `on_github.py` runs the loop "once per merge whichever comes first"
  (`ledger.loop_ran`). An event lost to a restart is caught by the next sweep and never runs twice.

So the one engine supports all three, and the worker, database and CLI of section 4 can hold them. Only the merge command still has a
real gap: no automatic rerun. Closing it changes the owner's own command, which "ALWAYS WORKS" (sf#172), so it should first be checked
with the owner. It belongs in its own ticket, stacked on this one: `ship merge` would enqueue a `merge` workflow keyed by
`repo#pr@commit`, with the update, the resolver, the gate, the merge and the event as steps, and wait for it. **Ours.**

## Unresolved

1. Whether `suspend=True` on `recv` matters: it needs DBOS Transact Enterprise [3]; without it a waiting run holds a thread in the
   worker, which is fine for tens of runs.
2. Which headless agent runs model steps on each harness: the worker reads `DURABLE_AGENT` (default `claude -p`); an AO or Pi
   install sets its own.

## Sources

1. DBOS, Database Connections: https://docs.dbos.dev/python/tutorials/database-connection ; Configuration:
   https://docs.dbos.dev/python/reference/configuration ; PyPI `dbos` (MIT, Python >=3.10): https://pypi.org/project/dbos
2. DBOS, Workflow Recovery: https://docs.dbos.dev/production/workflow-recovery ; Architecture, "How Workflow Recovery Works":
   https://docs.dbos.dev/architecture ; source `dbos/_recovery.py`: https://github.com/dbos-inc/dbos-transact-py/blob/main/dbos/_recovery.py
3. DBOS, Communicating with Workflows (`send`, `recv`, `suspend`): https://docs.dbos.dev/python/tutorials/workflow-communication ;
   Methods: https://docs.dbos.dev/python/reference/contexts ; Reliable Human-in-the-Loop: https://docs.dbos.dev/ai/hitl
4. DBOS Client (`enqueue`, `workflow_id`, reuse policy): https://docs.dbos.dev/python/reference/client ; Queue Worker example:
   https://docs.dbos.dev/python/examples/queue-worker
5. Pi Durable: https://earendil.com/posts/pi-durable/ ; https://github.com/earendil-works/pi/blob/main/packages/durable/README.md
6. Absurd: https://github.com/earendil-works/absurd
7. Temporal CLI `server start-dev --db-filename`: https://docs.temporal.io/cli/command-reference/server ;
   https://docs.temporal.io/develop/run-a-development-server
8. Restate: https://docs.restate.dev/server/overview ; https://restate.dev/
9. Hackathon: `docs/research/2026-10-23-human-near-the-loop-staff-coordination.md`, `docs/research/2026-10-23-off-the-shelf-ask-staff.md`,
   `docs/research/2026-10-23-dbos-typescript-facts.md`, `docs/adr/0004-wait-for-staff-answers-with-dbos.md`.
10. aip 0.7.0 (`aip/model/steps.py`: `run_script`, `launch`, `ClientTask.render`, `describe_next`), read on this Mac.
