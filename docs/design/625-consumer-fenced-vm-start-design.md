# sf#625: a dispatcher tick raised consumer_fenced on a brother-vm start

Small fix, one round. The dispatcher binds its Orca Run on the Mac before every call that names it, on every machine, and when Orca still answers `consumer_fenced` it binds again and retries that call once. Today view: `today.html` in the grill session (a sequence of the failure).

## Terms

- **Caller**: the Orca identity a command speaks as. The 10-minute tick speaks as `bot:GOD` (`DISPATCH_ORCA_FROM`); GOD's chat speaks as `bot:GOD` too. Avoid: "session", "user".
- **Run binding**: the one Run an Orca caller coordinates at a time, set by `orca orchestration run-use --id <run>`; the last `run-use` wins. Avoid: "lock", "ownership".
- **Fence**: Orca refusing a mutation whose `--run` is not the caller's bound Run (`consumer_fenced: This caller coordinates Run X, not Y`).

## Why

A run failed: a dispatcher tick raised on Braise-Lab/recsys#18.

```
orca orchestration worker-start ... --on brother-vm --run run_9846c507a3d5: error: consumer_fenced:
This caller coordinates Run run_70dcbeebc5c2, not run_9846c507a3d5.
```

`run_70dcbeebc5c2` is the CareHub onboarding design session's Run, started from GOD's chat. GOD's chat and the tick share the `bot:GOD` caller, so the chat's work moved the binding. #618 (carehub#1138, same signature) added `run-use` before `worker-start`, but only for Mac starts (`dispatcher/workers.py` `start()`: `if run and machine == 'local'`). A brother-vm start skips it, and this failure shows the fence for `worker-start --on <vm>` is checked on the Mac. The tick re-binds at its start (`host.bind_runs`), but any rebind between that and a start or send still fences it.

## Locked decisions

### How the dispatcher keeps its Run binding (q1)

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Bind on the Mac before every call that names the Run, every machine, and on consumer_fenced bind again and retry once** | good | good | mixed | good |
| B. Give the dispatcher its own Orca caller so nothing else moves its binding | good | mixed | poor | good |
| C. Only add run-use before VM starts | mixed | mixed | mixed | good |

**A.** It closes the hole #618 left (VM starts) and the race with GOD's chat (rebind and one retry), in one module, with no change to who receives worker reports. Its weakest axis is risk: two clients still share one binding, so a chat that rebinds between the retry's `run-use` and its call fails the tick again (two flips inside a second; rare, and the next tick recovers).

- B lost: workers' reports and asks are addressed to the caller that started them (`bot:GOD`, read by GOD's chat and `askrelay`); a new caller moves where every report lands and needs Orca bot setup on both machines. Pick it if the retry still fails on real ticks more than once a week.
- C lost: it fixes this signature only; a send to a VM worker or a rebind in mid-tick still fences.

## Routine choices

- The retry is one retry, only for `consumer_fenced`, only for commands that carry `--run` (`worker-start`, `send`); any other Orca error raises as today.
- `run-use` before a VM call is the plain Mac `run-use` (no `--environment`, which brother-vm refuses: `session_caller_host_boundary`).

## Verified facts

- `run_70dcbeebc5c2` is a Mac Run ("Peer survey for the CareHub onboarding design session"), holding ctx_a0003acb742f and its research workers.
- `dispatcher.yaml` gives every machine the same Run, `run_9846c507a3d5`.
- recsys#18 has since moved on (approved:grill, step:build): the failure was one tick.

## Interfaces and seams

```python
# dispatcher/workers.py
FENCED = re.compile(r'consumer_fenced', re.I)

def _bind(run) -> None:
    """Plain Mac run-use; no --environment (ADR 0004)."""

def _fenced_retry(cmd: list, run) -> str:
    """_orca(cmd); on consumer_fenced: _bind(run), then _orca(cmd) once more. Other errors raise."""

def start(...):   # _bind(run) for every machine, then _fenced_retry(worker-start ..., run)
def _send(...):   # _bind(run) for every machine, then _fenced_retry(send ..., run)
```

## Test plan

In `tests/test_dispatch_tracer.py` (fake orca):
- a brother-vm start runs `run-use --id <run>` (no `--environment`) before `worker-start --on brother-vm`;
- a VM send runs a plain `run-use` before `send --on` (the existing "no run-use" test changes to "no `--environment`");
- the fake answers the first `worker-start` with `consumer_fenced`: the tick binds again, retries once and starts the worker;
- a second `consumer_fenced` raises (no loop);
- a non-fence error is not retried.
Full suite: `python3 tests/run_all.py`.

## Out of scope

- A separate Orca caller for the dispatcher (option B).
- Changing GOD's chat to stop starting workers as `bot:GOD`.

## Risks

- Two flips within one retry still fail that tick; the next tick recovers.

## Deferred

None.

## Open threads

None.
