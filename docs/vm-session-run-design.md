# The dispatcher binds only its own Run (sf#897)

Design doc and spec for sf#897, from the design session of 8 Dec 2026 (visual: `docs/vm-session-run-visual.html`). A dispatcher tick raised `orca orchestration run-use --id run_b8dc5ffe829e: error: run_not_found` on carehub#1270, every tick since 7 Dec (first filed as #843, folded by mistake into #837, filed again as #897). The Run is brother-vm's own copy of the Run its design sessions belong to; the Mac knows them only under the dispatcher Run `run_9846c507a3d5`. Decision record: ADR 0045.

Owner's answers (8 Dec 2026, grill page): accepted the recommendation on Q1 (A) and Q2 (A) at 10:28 UTC, and on Q3 (A), Q4 (keep the constraint) and Q5 ("Approve spec") at 10:37 UTC. STATUS: spec approved by the owner (8 Dec 2026).

## Terms

- **Dispatcher Run**: the one Orca Run on the Mac the dispatcher coordinates every worker through, on every machine (`dispatcher.yaml` `machines.<m>.run`; today `run_9846c507a3d5` for all three). The only Run it binds. Avoid: the VM's run, mirror run.
- **Settled ticket**: a ticket its design session already grilled with the owner and filed with `file-change --settled`; that session is recorded as its design session and it skips the grill. Avoid: pre-approved ticket.
- **Gone worker** (sharpened): a worker the Mac's Orca has no record of, or whose workspace was removed. A `run_not_found` on a bind is first a wrong record and is healed once (ADR 0045).

## Why

The owner's pricing-page fix carehub#1270 stopped at its prototype step on 7 Dec and every tick filed or held a factory failure for it. Seven more carehub tickets (#1279 to #1285) carried the same wrong record for their design session and would fail the same way the next time that session gets a round.

## Diagnosis (diagnosing-bugs)

- **Reproduce.** On the Mac, `orca orchestration run-use --id run_b8dc5ffe829e` fails with `run_not_found`; `orca orchestration run-list` on the Mac has no such Run. On brother-vm, `run-list` shows `run_b8dc5ffe829e` ("Coordinated from MacBook Pro") and `worker-show --dispatch ctx_de7bc6786709` answers `runId: run_b8dc5ffe829e`.
- **The Mac's view.** `orca orchestration worker-show --dispatch ctx_de7bc6786709 --json` on the Mac (no `--environment`) answers `runId: run_9846c507a3d5, server: brother-vm`; the same for `ctx_c60001b9cce5`.
- **Path 1, carehub#1270.** Its record: `ctx_de7bc6786709`, `run: null`, `machine: brother-vm`. The prototype step resumes the design session: `workers.resume` takes `run = ref.run or st.run`, where `st = status(ref)` ran `worker-show --environment brother-vm` and got brother-vm's own `run_b8dc5ffe829e`; `_send` → `_bind` → `run-use` on the Mac → `run_not_found` → `OrcaError` → the tick's per-task catch → a fix issue.
- **Path 2, carehub#1279 to #1285.** `bin/dispatch settle()` (`file-change --settled`), run by design session `ctx_c60001b9cce5` on brother-vm, records `WorkerRef(origin, None, args.machine)` with `--machine` defaulting to `local`, then `run = workers.status(ref).run`, which on brother-vm is `run_b8dc5ffe829e`. Result: machine `local`, run `run_b8dc5ffe829e`.
- **Why the dispatcher's own workers work.** `workers.start` records the Run from `worker-start --run run_9846c507a3d5` output, which is the dispatcher Run.
- **Minimised.** Any recorded worker on a non-Mac machine whose Run is missing, or whose record was written by a command running on that machine, ends with that machine's own Run number.

## Locked decisions

1. **Only the dispatcher Run is recorded and bound** (Q1, A, accepted). The Run comes from `dispatcher.yaml` for the worker's machine; the machine comes from the Mac's record of the worker (`server`), or the machine the filing command runs on. A Run number another machine reports is never recorded or bound.

   | Option | User experience | Correctness | Risk | Cost |
   |---|---|---|---|---|
   | **A: dispatcher Run from settings, machine from the Mac's record** | good | good | good | good |
   | B: ask the Mac's Orca for the Run on every resume | good | good | mixed | mixed |
   | C: bind brother-vm's number on brother-vm | good | poor | poor | good |

   B lost: one more Orca call per resume for Runs other than the dispatcher Run, which do not exist today. C lost: Orca refuses a cross-machine bind (`session_caller_host_boundary`, ADR 0004).

2. **Old records: hand repair now, plus a heal in code** (Q2, A, accepted).

   | Option | User experience | Correctness | Risk | Cost |
   |---|---|---|---|---|
   | **A: correct the eight records now, and heal a refused Run in code** | good | good | good | good |
   | B: heal in code only | mixed | good | good | good |
   | C: hand repair only | good | mixed | mixed | good |

   B lost: #1270 would wait for the merge. C lost: misses any wrong record not checked by hand.

   **Done 8 Dec 2026, 10:29 UTC:** the `dispatch:workers` records of carehub#1270 (`ctx_de7bc6786709`) and #1279 to #1285 (`ctx_c60001b9cce5`) now say `run: run_9846c507a3d5, machine: brother-vm`. Backups of the old bodies: `~/tmp/sf-897/backup-<n>.md` on the Mac.

3. **The heal runs before the gone-worker rule** (Q3, A, accepted). Rejected: B, keep #837's rule (a live session with a wrong number on file would be replaced by a fresh one). ADR 0041 Q3 (open PR #862) reads `run_not_found` on a resume or send as a gone worker and starts a fresh session. With this spec, a `run_not_found` on a bind first re-reads the worker from the Mac's Orca; only a worker the Mac does not know is gone.

## Routine choices

- The heal tries once per call; a second `run_not_found` after the heal raises as today (a factory fault, filed per ADR 0041's hold rules).
- The corrected Run and machine are written to the issue's `dispatch:workers` record in the same tick, so the next tick binds the right Run without a heal.

## Verified facts

- `dispatcher.yaml` names `run_9846c507a3d5` as the Run of `local`, `brother-vm` and `my-pc`.
- `host.bind_runs` already binds every configured machine Run from the Mac.
- The Mac's `worker-show` without `--environment` returns the Mac's record of a VM worker (`stage: server_record`, `server: brother-vm`, `runId: run_9846c507a3d5`).
- `bin/dispatch` needs `~/.orca/bots/god/venv/bin/python` on the Mac (Homebrew Python 3.15 has a broken pyexpat and no yaml).

## Interfaces and seams

```python
# dispatcher/workers.py
def dispatcher_run(config, machine: str) -> Optional[str]:
    """The dispatcher Run for a machine: config.machines[machine].run. The only Run start, resume, send and settle record or bind."""

@dataclass(frozen=True)
class MacRecord:
    run: Optional[str]       # runId in the Mac's own worker-show (no --environment)
    machine: str             # 'server' in that record, else 'local'

def mac_record(dispatch: str) -> Optional[MacRecord]:
    """`orca orchestration worker-show --dispatch <d> --json` on the Mac, without --environment, following handedOnTo.
    None when the Mac's Orca does not know the worker (a gone worker, ADR 0041)."""

class RunHealed(Exception):     # or a return value: the caller records the corrected ref
    ref: WorkerRef

def _send(machine, run, args, ref=None) -> Optional[WorkerRef]:
    """Bind, then send (ADR 0004). On run_not_found from the bind: read mac_record(ref.dispatch); when the Mac knows the worker,
    bind its Run (or the dispatcher Run of its machine), send, and return the corrected WorkerRef for the caller to record with
    ledger.record_worker. When the Mac does not know it, raise as today (gone worker). A second run_not_found raises."""

def resume(task, ref, step, role, st, state) -> Optional[WorkerRef]:
    """run = ref.run or the dispatcher Run of ref.machine; never st.run from a worker-show --environment <machine>."""

# Status.run keeps what Orca said, but nothing binds a Status.run read with --environment.
```

```python
# bin/dispatch settle()
# machine: --machine when given; else the Mac's record's server when the command runs on the Mac; else this machine's name
#          (the config entry whose host is this host); never a silent 'local' on a VM.
# run:     dispatcher_run(config, machine), never workers.status(ref).run.
```

The tick records a returned corrected ref with `ledger.record_worker(task, ref)` wherever it calls `resume` or `send` for a task.

## Test plan

Unit tests with a faked `orca` (the pattern of `tests/test_dispatch_*` that stub `workers._orca`):

1. **Path 1 regression:** a VM worker recorded with `run: None`; `worker-show --environment brother-vm` answers `run_b8dc...`; resume binds `run_9846...` (the dispatcher Run), never `run_b8dc...`.
2. **Path 2 regression:** `settle` run with no `--machine` for a worker the Mac's record puts on brother-vm records `machine: brother-vm, run: run_9846...`; run "on the VM" (faked hostname/config) it records that VM and the dispatcher Run, never the VM's own number.
3. **Heal:** a record with `run_b8dc...`, machine `local`; the first `run-use` fails `run_not_found`; the Mac's record says `run_9846..., server brother-vm`; the send goes out with `--on brother-vm --run run_9846...` and the tick writes the corrected record; no fix issue.
4. **Heal fails:** the second `run-use` also fails `run_not_found` → raises (a fix issue per ADR 0041's hold rules).
5. **Gone:** the Mac's Orca does not know the worker → the gone-worker path (fresh session, ADR 0041), not a heal.
6. **The eight records:** a replay test parsing the corrected carehub#1270 record loads `run_9846..., brother-vm`.

Verification: no user-level verification run (no screen or user flow changes) and no formal model (one bounded retry; the heal is a single step covered by tests 3 to 5). After merge, the implementor confirms on the Mac that the next tick moves carehub#1270 to its prototype step with no tick error.

Size: small; one implementor in one PR touching `dispatcher/workers.py`, `bin/dispatch` and a new test file.

## Out of scope

- Merging or rebasing PR #862 (sf#837); this PR lands in either order, and its tests state the heal-before-gone order.
- Any Run other than the dispatcher Run (GOD's own one-off Run).
- The Python 3.15 pyexpat break on the Mac.

## Constraints

- A refused Run is healed at most once per bind; a second refusal raises and files a fix issue under ADR 0041's hold rules. (owner, 8 Dec 2026, Q4: "Keep the line")

## Risks

- A future second dispatcher Run per machine would make `dispatcher.yaml` the place to name it; the heal still covers a mismatch.
- If PR #862 lands first without this, a `run_not_found` would start a fresh design session for a session that is still alive; Q3 settled the order: the heal first.

## Deferred

None.

## Open threads

None.
