# A worker stopped by the AI account is waited out, never filed (sf#881)

When a worker's turn ends because the AI provider refused the model call for its machine's account (a 403 such as "OAuth
authentication is currently not allowed for this organization"), the dispatcher recognises the refusal in Orca's stop report,
asks the worker nothing and files nothing, resumes the same worker every 15 minutes, and after 30 minutes still refused puts one
line per machine on the owner's waiting list that clears itself when a resume works. The checked statechart is
`docs/account-refusal-stop-visual.html` (proposed) beside `docs/account-refusal-stop-today.html` (today, both rules broken); the
model is `models/accountstop/StopHandling.tla`. Size: small, one ticket (this issue), built in one PR. ADR 0043.

## Terms

- **Account refusal**: a worker's turn ended because the AI provider refused the model call for that machine's account (401 or 403
  permission or authentication error, or the model plugin reporting every account cooling down). The worker and its work are
  intact. Avoid: crash, factory bug, worker ended without worker_done.
- **Stop report**: Orca's mail "Worker stopped without reporting" (GLOSSARY). Avoid: crash.
- **Fix issue**: the issue the dispatcher files in software-factory when a run fails, label `fix`, one per failure signature.

## Why

8 Dec 2026, 06:18 and 06:24 UTC: two workers on brother-vm (sf#800's build, ctx_c8fc4a004441; carehub#1255's design session,
ctx_b6f60caff046) got from Anthropic:

```
Error: 403 {"type":"error","error":{"type":"permission_error","message":"OAuth authentication is currently not allowed
for this organization.","details":{"error_code":"oauth_not_allowed_for_organization"}}}
```

Their turns ended; Orca mailed a stop report for each, with that error in its "Last output". `fixes.classify` tests `NETWORK`, then
`PROVIDER` (5xx only), then `NO_DONE` ("ended ... without ... worker_done"), so the report is `no-worker-done`, `factory=True`. The
first report asked the worker "are you waiting?" (sf#656), which a worker with no working model cannot answer; the second filed a
factory fix with `step:grill`: #880 and #881, each with its own design session. Reproduced: `fixes.classify(<#881's tail>, 'grill')`
returns `Failure('no-worker-done', 'grill', transient=False, factory=True)`, and `askrelay.stop_verdict` returns `ask`.

The same refusal hit 12 Mac workers on 7 Dec from 05:53 to 06:25 UTC (Pi session logs: 731, 755, 782, 797, 798, 802 builds, 807
and 809 grills, critic-810, carehub-1230, paino-176, GOD); each worked again once the account did. The Mac's model plugin
(pi-multiprovider) has one Anthropic OAuth account, marks a 403 `auth` and rests the account, but with no other account the raw 403
reaches Pi, which does not retry it.

## Locked decisions

### 1. An account refusal is waited out and resumed (owner, 8 Dec 2026: accepted Q1 A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **Wait it out: no ask, no fix issue; resume the same worker every 15 minutes; after 30 minutes one waiting-list line per machine, cleared when a resume works** | good | good | mixed | good |
| Resume once at once, then a log-only ticket | mixed | poor | mixed | good |
| A one-question page at once; resume on the answer | poor | good | good | good |

Resume-once lost: both refusals seen lasted about 30 minutes, so an immediate resume is refused again. Page-at-once lost: both
cleared by themselves. Weakest axis of the pick (risk): an account that never comes back (a lapsed plan) waits 30 minutes before the
owner hears. Same answer as an Orca outage (ADR 0034).

### 2. The worker's model plugin is not patched (owner, 8 Dec 2026: accepted Q3 A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **The dispatcher's wait-and-resume is the one handler** | good | good | good | good |
| Also patch pi-multiprovider on every machine to retry a 403 | good | mixed | poor | good |
| Add a second Anthropic account (API key) | good | good | good | poor |

The plugin patch lost: lost on every plugin update (the 7 Dec rate-limit patch never reached brother-vm). A second account is a
spending choice the owner can make any time without changing this design.

## Routine choices

- #880 (same cause, sf#800's build on brother-vm, 6 minutes earlier) is folded into this issue (owner, 8 Dec 2026: accepted Q2 A).
  #877 (a worker waiting on background runs with no Waiting note) is a different stop and stays.
- The refusal is recognised from the model error in the stop report's text, never from the machine name: HTTP 401 or 403 with
  `permission_error` or `authentication_error`, `oauth_not_allowed`, "OAuth authentication is currently not allowed", and the
  plugin's "has no account available until" / "every account is cooling down". It is tested before `NO_DONE`, so a stop report
  carrying a refusal is never a `no-worker-done`.
- A refusal is per machine (each machine has its own account): the waiting-list line names the machine and counts its waiting tasks.
- A resume while the account still refuses ends in another stop report with the refusal: it only keeps the wait going (no ask, no
  filing, the first-refused time kept).
- The wait clears for a worker when any mail from it is not a refusal (worker_done, status, a question, a stop report without a
  refusal) or its turn is seen running after a resume; the machine's line clears when no worker there is waiting.
- A refusal in a fix run is treated the same (it is not a failure of the fix).

## Verified facts

- The log tails of #880 and #881 both carry `oauth_not_allowed_for_organization` from brother-vm (paths `/home/azuraith`).
- `fixes.PROVIDER` matches only 5xx; nothing in `dispatcher/fixes.py` recognises a 401/403.
- `askrelay.stop_verdict` asks once on a `no-worker-done` stop; `bin/dispatch#failed` files on the second.
- pi-multiprovider `defaultDisposition` maps 401/403 to `auth`, retryable, with an auth cooldown; the Mac has one Anthropic account.
- Precedent: `reach.mark_down` / `outage_lines` in `bin/dispatch` keep a first-down time in `<state>/unreachable/<machine>.since`
  and write a waiting-list line after 30 minutes (ADR 0034).

## Interfaces and seams

```python
# dispatcher/fixes.py
REFUSED = re.compile(r'\b40[13]\b[^\n]*(?:permission_error|authentication_error)|oauth_not_allowed|OAuth authentication is currently '
                     r'not allowed|has no account available until|every account is cooling down', re.I)

def classify(text: str, role: str = '') -> Optional[Failure]:
    """... REFUSED is tested first: Failure('account', '', transient=False, factory=False, 'the AI account refused the worker')."""

# dispatcher/refusal.py (new; shaped like reach.py's outage record)
def note(state: Path, machine: str, dispatch: str, now: float | None = None) -> None:
    """A worker on `machine` was refused: keep the machine's first-refused time and the worker in <state>/refused/<machine>.json."""
def due(state: Path, now: float | None = None, every_minutes: int = 15) -> list[str]:
    """The dispatch ids whose last resume is at least `every_minutes` old."""
def resumed(state: Path, dispatch: str, now: float | None = None) -> None: ...
def cleared(state: Path, dispatch: str) -> None:
    """The worker answered with something that is not a refusal: it leaves the wait; a machine with none left loses its line."""
def lines(state: Path, now: float | None = None, after_minutes: int = 30) -> list[dict]:
    """[{machine, since, tasks}] for the waiting list."""

# dispatcher/askrelay.py
def stop_verdict(...) -> str:   # an account refusal is 'other' (never 'ask')

# bin/dispatch
def event_one(...): ...         # an escalation whose failure.kind == 'account' -> refusal.note, no failed(); any other mail from a
                                # waiting worker -> refusal.cleared
def tick(...): ...              # refusal.due -> workers.send(ref, 'Resume: the AI account refused your last call', ...);
                                # askpage.write_waiting(... + outage_lines(...) + refusal_lines(...))
```

## Test plan

- `tests/test_dispatch_fixes.py`: the real #880 and #881 tails (fixtures) classify as `account`, `factory=False`; a stop report with
  no refusal still classifies `no-worker-done`; a 5xx still `provider`.
- `tests/test_askrelay*.py`: `stop_verdict` on a refusal tail is `other`, so no "are you waiting?" message is sent.
- Dispatcher event tests: a refusal stop files nothing and calls no `fixes.file`; a second refusal stop keeps the first-refused time;
  a resume is sent at 15 minutes and not before; a waiting-list line appears at 30 minutes, names the machine and task count, and goes
  when a non-refusal mail arrives from the worker.
- Formal model: the sketch in `docs/models/accountstop/` moves to `models/accountstop/StopHandling.tla` with its handler lines updated to the real
  functions; `statechart handlers` passes on the PR head; each path of `paths.json` (proposed config) is replayed against
  `classify`/`stop_verdict`/`event_one` in the test suite, with a mutation (drop the `REFUSED` test) turning a replay red; the today
  config keeps breaking both rules (the red twin).

Verification: a formal model, because this is a retry loop over stop reports where a wrong turn files bugs or loses a worker
(the statechart above, run in the suite). No user-level verification run: no screen changes except one waiting-list line, which
reuses the outage line's rendering.

## Constraints

- A worker refused by the AI account is resumed every 15 minutes while the refusal lasts (owner, 8 Dec 2026: accepted Q1 A).
- The owner hears only after 30 minutes of refusal, as one waiting-list line per machine that clears itself (owner, 8 Dec 2026:
  accepted Q1 A).
- An account refusal never files a fix issue and never asks the worker whether it is waiting (owner, 8 Dec 2026: accepted Q1 A).
- The resumes have no end: they go on every 15 minutes until the account works or the task is closed (owner, 8 Dec 2026: accepted "Keep").

## Out of scope

- Adding a second Anthropic account or changing pi-multiprovider (Q3).
- Bringing carehub#1255 and sf#800's workers back now: they are resumed by hand when this ticket's build starts if still stopped.
- #877's stop (a worker waiting on background runs without a Waiting note).

## Risks

- An account that never comes back waits 30 minutes before the owner hears; after that the line stays up and resumes keep running.
- A new refusal wording from the provider falls through to today's path; the fixture test names each known wording.

## Deferred

None.

## Open threads

None.
