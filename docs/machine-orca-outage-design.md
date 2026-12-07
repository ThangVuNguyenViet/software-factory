# A machine whose Orca stops answering is waited out, never filed (sf#731)

When a machine's Orca runtime does not answer the Mac, the dispatcher marks that machine down for the tick, skips the tasks whose
workers run there (no resume note, no fix issue, no new work placed there), writes one log line an hour, and after 30 minutes down
puts one line on the owner's waiting list that clears itself when the machine answers. Separately, a failure files at most one fix
issue a day, from the dispatcher's own record, so a lagging GitHub search or a folded duplicate never files the same failure again.
The checked statechart is `docs/machine-orca-outage-visual.html` (Proposed.tla; Today.tla shows the bug). Size: small, one ticket
(this issue), built in one PR.

## Terms

- **Orca outage**: a machine whose Orca runtime does not answer the Mac (`remote_runtime_unavailable`, `runtime_timeout`), so nothing
  running there can be read or reached. Avoid: tick error, factory bug.
- **Fix issue**: the issue the dispatcher files in software-factory when a run fails, labelled `fix`, one per failure signature.
  Avoid: fix task card.

## Why

6 Dec 2026, 19:53 to 20:06: brother-vm's Orca stopped answering. Each minute's tick called `worker-show --environment brother-vm` for
every task whose worker runs there, got an `OrcaError`, treated it as a transient tick error (`fixes.tick_error`), wrote a one-time
`resumed-<digest>` note on the task, and on the next error filed a fix issue. Result: 8 fix issues (#720 to #731) in 13 minutes, three
folded by the fold step into unrelated tasks (#702, #703). #730 and #731 were filed 7 seconds apart because `fixes.existing` reads
`gh issue list`, which lags a new issue by seconds. The same flood happened before for one merge conflict (#631 to #638). brother-vm
was down again from about 02:57 on 7 Dec (Orca and ssh). The workers there were never broken, only unreachable.

## Locked decisions

### 1. Tasks on a machine whose Orca does not answer wait (owner, 7 Dec 2026: accepted "They wait")

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **They wait: machine down for the tick, its tasks skipped, no note, no fix issue, nothing placed there, one line an hour** | good | good | mixed | good |
| Today: one note, then a fix issue per signature | poor | poor | mixed | poor |
| Move the tasks to the Mac with fresh sessions | mixed | poor | poor | poor |

Today's behaviour lost: an outage is not a code bug, so each filing wastes a design session and floods the fold step. Moving tasks lost:
it throws away warm sessions that come back intact when the machine answers. Weakest axis of the pick (risk): a machine that never comes
back would wait silently, which decision 2 covers. ADR 0033.

### 2. The owner hears after 30 minutes down (owner, 7 Dec 2026: accepted)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **After 30 minutes down, one waiting-list line ("brother-vm's Orca has not answered since 02:57; 5 tasks wait", what to try), cleared when it answers** | good | good | good | good |
| The same line after 2 hours | mixed | good | mixed | good |
| Only the hourly log line | poor | mixed | poor | good |

### 3. One failure files at most one fix issue a day, from the dispatcher's own record (owner, 7 Dec 2026: accepted, in this ticket)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **In this ticket: a local record of filed signatures, at most one fix issue per signature per day, whatever GitHub shows or whether the earlier one was folded** | good | good | good | good |
| A separate ticket | mixed | good | mixed | mixed |
| Leave filing as it is | poor | poor | poor | good |

## Routine choices

- The outage errors are recognised by Orca's error codes in the message (`remote_runtime_unavailable`, `runtime_timeout`, "Could not
  connect to the remote Orca runtime", "Remote Orca runtime closed the connection"), never by the machine name.
- A machine marked down stays down for the rest of that tick (one failed call per machine per tick, not one per task); the next tick
  probes afresh, like `reach.forget()` does for ssh.
- A task skipped for an outage keeps its earlier gate fingerprint out of the skip cache (it is checked again next tick) and its
  waiting-list entries stay.
- The ssh-offline machines from `reach` count as down too: their tasks are skipped the same way, not only unplaced.
- A `local` Orca error is not an outage (the Mac's own Orca failing is a real failure) and keeps today's path.

## Interfaces and seams

```python
# dispatcher/workers.py
class MachineDown(OrcaError):
    """The machine's Orca runtime does not answer the Mac. Raised by _orca for a call with --environment <machine>."""
    machine: str

OUTAGE = re.compile(r'remote_runtime_unavailable|runtime_timeout|Could not connect to the remote Orca runtime|'
                    r'Remote Orca runtime closed the connection', re.I)
# _orca(cmd, machine): when the call carried --environment <m> and the error matches OUTAGE, raise MachineDown(m, message)

# dispatcher/reach.py
def mark_down(machine: str, why: str, state: Path, now: float | None = None) -> None   # this tick: down; first-down time kept in <state>/unreachable/<m>.since
def down(machine: str) -> bool                                                          # down this tick (Orca or ssh)
def back_up(machine: str, state: Path) -> None                                          # clears .since, so the waiting line goes
def outages(state: Path, now: float | None = None, after_minutes: int = 30) -> list[dict]  # [{machine, since, tasks}] for the waiting list

# bin/dispatch#tick
#   before tick_task: a task whose live worker (primary/design/implementor ref) is on a down machine -> say(task, 'wait', why=...)
#   except workers.MachineDown as err: reach.mark_down(err.machine, ...); say(task, 'wait', why=f'{err.machine} Orca down'); no failed()
#   after the loop: WAITING += outage lines from reach.outages(state) (key 'outage:<machine>', no url: what to try in `what`)

# dispatcher/fixes.py
def file(repo, failure, log, task_id, running=None, code_root=None, state: Path | None = None) -> tuple[int | None, str]
#   <state>/filed.json {signature: {"issue": n, "at": epoch}}: a signature filed in the last 24 h returns (n, 'known') before any gh call;
#   written right after `gh issue create` returns.
```

## Verification

- **Formal model, yes**: retries and machine state across ticks are where this bug lived. `Proposed.tla` (copy in
  `tests/models/machine-outage/`) is checked by the statechart command in the test suite; each action names its handler (`_orca`,
  `reach.mark_down`, `reach.back_up`, `tick`, `place`), and the `paths.json` paths are replayed as unit tests against `tick` with a fake
  Orca that answers `remote_runtime_unavailable`. Rules: an outage never files; after 30 minutes down the line is on the waiting list; the
  line is there only while the machine is down; nothing is placed on a down machine.
- **No user-level verify run**: the only thing the owner sees is one waiting-list line; a unit test on `askpage.write_waiting`'s input
  covers it.

## Test plan

1. Regression from the real log: a tick where `worker-show --environment brother-vm` fails with the 6 Dec message for two tasks, run twice:
   no fix issue filed, no `resumed-` note written, both tasks said as `wait`, exactly one `worker-show` call to brother-vm per tick.
2. `runtime_timeout` and "closed the connection" behave the same.
3. A local Orca error still takes today's path (note, then fix issue).
4. 29 minutes down: no waiting line; 31 minutes: one line naming the machine, since-time and task count; machine answers: line gone.
5. Placement skips a machine marked down by Orca, not only by ssh.
6. Filing: two `file()` calls for one signature with `gh issue list` returning nothing both times: one `gh issue create`. A signature
   filed 25 hours ago files again. A folded (closed) duplicate within 24 hours does not file again.
7. TLC model check of `Proposed.tla` and the replayed paths (above).

## Out of scope

- Why brother-vm's Orca drops (VM health, pairing, the tunnel): an operations matter, not this code.
- Moving tasks off a down machine.
- #703 (a worker's own run-use refusal) and #702 (resume a task that lost its worker): unrelated tickets that had outage issues folded
  into them by mistake; their PRs do not need to handle outages.

## Risks

- An Orca error message that changes wording would fall back to today's path (filing once a day, thanks to decision 3).
- A machine that is down for days keeps its tasks waiting; the waiting-list line is the only signal.

## Deferred

None.

## Open threads

None.
