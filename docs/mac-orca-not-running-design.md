# When the Mac's own Orca is not running, the dispatcher waits (sf#864)

On 7 Dec 2026 at 18:32 UTC the Orca app on the Mac stopped answering for a few minutes (it was closed or restarting: its runtime
file `orca-runtime.json` could not be read). Every task whose tick called Orca in that window failed with `runtime_unavailable`. The
first tick wrote a "resumed" note on each of about 25 tasks; the next tick filed two `fix` issues, #863 and #864, one per Orca command,
and each started a design session. Nothing was broken in the factory: the app came back and the loop went on. This spec makes the
Mac's Orca not running a wait, the same as any machine whose Orca does not answer (ADR 0034), counted by the outage clock that sf#829
(PR #869, ADR 0041) adds: no resume notes, no fix issue, one outage issue only when it lasts over 30 minutes. Pictures: the checked
statechart of today and of the proposal (`docs/mac-orca-not-running-today.html`, `docs/mac-orca-not-running-visual.html`).

## Terms

- **The Mac's Orca not running**: the Orca app on the Mac does not answer at all: the CLI fails with `runtime_unavailable` because it
  cannot read `~/Library/Application Support/orca/orca-runtime.json` (the app is closed, restarting or updating). Avoid: "local
  outage" for any other local Orca error.
- **Outage** (ADR 0034, 0041): a machine whose Orca does not answer; tasks there wait, and one outage issue is filed after 30 minutes.

## Why

The owner's factory files a `fix` issue, and so a design session, for a failure in the factory. An Orca restart on the Mac is not a
failure in the factory, so it must cost no issue and no session. The earlier design for machine outages (sf#731,
`docs/machine-orca-outage-design.md`, line 65) kept "a local Orca error is not an outage (the Mac's own Orca failing is a real
failure)". That holds for a local error the app returns (`invalid_argument`, a refused command), but not for the app not running at
all, which is what happened here.

## Diagnosis (diagnosing-bugs)

- Reproduced: on PR #869's head, `fixes.unreachable()` is False for both logged messages
  (`orca orchestration worker-show ... error: runtime_unavailable: Could not read Orca runtime metadata at ...` and the same for
  `run-use`), so after #869 the same outage still writes resume notes and files one `tick-error:<step>:runtime_unavailable` issue.
- Cause: `UNREACHABLE` in `dispatcher/fixes.py` (PR #869) and `OUTAGE` in `dispatcher/workers.py` match only the remote codes
  (`remote_runtime_unavailable`, `runtime_timeout`, ...); the Mac's own `runtime_unavailable` falls through to `fixes.tick_error`,
  which is transient: the first tick writes a `resumed-<digest>` note on every task (a GitHub write each), the next tick files.
- Second fault, same path: the `resumed-<digest>` note never expires, so a second outage days later files on its first tick.
- Log evidence: `~/.orca/bots/god/loop.log` has 89 `Could not read Orca runtime` lines in four windows; the 18:32 window gave
  `fix-resume` on ~25 tasks, then #863 (`run-use`) and #864 (`worker-show`). #863 is closed as a duplicate of this issue.

## Locked decisions

- **Only the Mac's Orca not running (`runtime_unavailable: Could not read Orca runtime metadata`) becomes a wait, like any machine
  whose Orca does not answer; every other error from the Mac's Orca still files as today** (owner, 8 Dec 2026, q1: accepted A).

  | Option | UX | Correct | Risk | Cost |
  | --- | --- | --- | --- | --- |
  | **A: only "not running" waits** | good | good | good | good |
  | B: every Mac Orca error waits | mixed | poor | poor | good |
  | C: keep today (note, then fix issue) | poor | mixed | good | poor |

  B lost: a refused command from the Mac's Orca is a real factory fault (the fix issue history shows them). C lost: a restart costs
  ~25 GitHub writes and a design session per Orca command, for nothing broken.
- **The Mac gets the same 30 minutes as the other machines: one outage issue past 30 minutes down, cleared when Orca answers**
  (owner, 8 Dec 2026, q2: accepted A). B (never file for the Mac) lost: a crash while the owner is away would leave no record.

## Routine choices

- The fix lands after sf#829's PR #869 and builds on its `fixes.unreachable`, `machine_of` and outage clock (`host.outage_due`):
  the same files, so the ticket is blocked by #829.
- `housekeeping`'s `run-use` error stays as it is (said in the loop log, never filed).

## Interfaces and seams

```python
# dispatcher/fixes.py (on top of PR #869)
UNREACHABLE = re.compile(r'remote_runtime_unavailable|Could not connect to the remote Orca runtime|'
                         r'\bruntime_unavailable: Could not read Orca runtime metadata|'          # the Mac's Orca is not running
                         r'ssh: connect to host [^\n]*(?:Connection refused|timed out)|'
                         r'ssh: [^\n]*(?:Connection timed out|Operation timed out|No route to host)', re.I)

def machine_of(text: str, default: str) -> str: ...   # unchanged: no --environment in the command -> the task's machine, 'local'
```

`bin/dispatch` `tick()` and `failed()` already route `fixes.unreachable(...)` to the outage path (wait line, `DOWN_NOW`, `outages()`);
no new branch. The waiting line names the Mac: "held: the Orca on the Mac does not answer; looked at again next tick".

## Test plan

- `tests/test_dispatch_fixes.py`: the two logged 7 Dec messages are `unreachable` and their machine is `local`; an
  `invalid_argument` from the Mac's Orca is not.
- Replay of 7 Dec 18:32 (`tests/test_dispatch_tracer.py` fake Orca failing `worker-show` and `run-use` with the logged text for 3
  ticks, then answering): no `resumed-` note written on any task, no issue filed, each task says `wait`; after it answers, the tasks
  tick normally. The same failure held past 30 minutes files exactly one outage issue for `local`, never a fix issue.
- The model: `docs/models/mac-orca-outage/MacOrcaOutage.tla` with its configs and view; the four rules hold
  on `none.cfg` and each red twin (`today`, `early`, `repeat`) breaks its rule. Its `TickWhileDown` paths are the replay above.
- Formal model: yes, the statechart above, because the bug is a retry/outage flow and a wrong step costs a design session per
  outage. User-level verification run: none, no flow the owner sees changes except one waiting-list line.

## Out of scope

- Any other local Orca error (`invalid_argument`, `consumer_fenced`, a refused command): keeps today's path.
- Expiring old `resumed-` notes on tasks in general (a transient note for a real failure); this spec stops writing them for an outage.
- Restarting Orca automatically.

## Constraints

- The Mac's Orca not running is filed only after 30 minutes down, as one outage issue, never a fix issue (owner, 7 Dec 2026, sf#829
  q8 A: "30 minutes before an outage is filed"; extended to the Mac by the owner's q2 A, 8 Dec 2026).

## Risks

- A real local Orca fault that shows as `runtime_unavailable` (the runtime file corrupt while the app runs) waits 30 minutes before
  anyone hears of it. The outage issue then names it.

## Deferred / Open threads

None.

## Approval

Approved by the owner on 8 Dec 2026 (q3: Approve spec). One ticket: this issue, #864, blocked by #829 (PR #869).
