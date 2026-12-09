# Tick errors: hold a fix while a change to the same code is in flight; a gone worker files nothing (sf#837, #843, #844)

A tick error no longer files a fix issue while a software-factory PR that changes the failing file is open, or merged but not yet loaded by the running dispatcher. Once that change runs, the error coming back files the issue; a quiet day drops it. A held error that waits 2 days, or whose PR closes unmerged, files anyway. Orca saying a worker's run or workspace is gone (#843, #844) gets the task a fresh session, never a fix issue. One shown-title helper and one parametrised tick test guard against titles that broke the tick before. The checked statechart is in `docs/tick-error-fixes-visual.html` (proposed flow; both rules hold), its model in `models/tickfix/`. ADR 0041 records the decisions.

Size: medium, one PR (about 250 lines of code and tests in `dispatcher/fixes.py`, `dispatcher/workers.py`, `bin/dispatch`, `dispatcher/weekly.py`, plus tests). No `/to-tickets` split.

## Terms

- **Fix issue**: the issue the dispatcher files by itself when a run or a tick fails, one per failure signature a day (#560, sf#731). Avoid: bug ticket, error card.
- **Held fix**: a tick error noted but not filed, because a change to the file it names is in flight (GLOSSARY). Avoid: snoozed, suppressed.
- **Gone worker**: a worker Orca no longer knows (`run_not_found`, its workspace removed); the task gets a fresh session (GLOSSARY). Avoid: dead worker, tick error.

## Why

The issue, from the #647 retro: "Tick errors file a fix issue per signature even when the task named in the error is itself already changing or removing the failing code. #647 ... was built and merged (PR #651 ...) while #646 deleted the owner cards entirely (91a5260), so the fix was dead on arrival; same family as #643 ... and #623." Folded in: #843 (`run-use`: `run_not_found`, carehub#1270) and #844 (`send`: "The workspace ... was removed; start a new worker with worker-start", carehub#1230), both filed as tick errors.

## Locked decisions

### Q1. When a tick error waits instead of filing

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Hold while an open (or merged, not loaded) software-factory PR changes a file in the error's traceback; with no file, hold only while the named task is a factory task in build** | good | good | mixed | good |
| B. Hold whenever the named task is in build or merged within a day | mixed | mixed | mixed | good |
| C. No hold; the fix's design session checks | poor | mixed | good | poor |

**Decided: A** (owner, 7 Dec 2026, accepted). B lost because errors often name a product task (carehub#1230, #1270) while factory code fails. C lost because each dead error costs a grill round. A's weak axis is risk: a real error in a file an unrelated open PR also touches waits until that PR merges, which the 2-day cap bounds.

### Q3. Gone workers

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. "workspace was removed" and `run_not_found` on a resume or send are a gone worker: fresh session, logged once, no fix issue** | good | good | mixed | good |
| B. Keep filing, one per Orca error code a week | poor | poor | good | mixed |

**Decided: A** (owner, 7 Dec 2026, accepted). Orca's own message says to start a new worker, and the dispatcher already has that path (ADR 0023). Risk: frequent run loss is hidden, so each replacement is counted in the weekly report.

## Routine choices

- Q2, what ends a hold (recommended A, not answered on the page; built as recommended unless the owner changes it at Approve spec): once the PR merges and the dispatcher runs it, the same error again files the fix issue, and a day without it drops the hold with one log line; the PR closing unmerged, or 2 days held, files it anyway.
- Q4 (owner, accepted A): one `shown_title(task)` helper for every task title that reaches an ask page or a worker message, plus one parametrised tick test; no Result type.
- `stable_pane_required` (#807) stays its own fix issue; it is not a gone worker.

## Verified facts

- The cards that raised are gone (91a5260); `dispatcher/status.py:46` already falls back to a plain block on `fmt.check` problems. No other `fmt.check` call is in the tick.
- `workers.status_or_gone` maps "not found" to `stage='gone'` (fresh session), but `workers.resume` and `workers.send` call `_bind`/`_send`, which raise `OrcaError` on the same Orca answer; the tick then files it (`bin/dispatch` tick loop, `failed(... fixes.tick_error ...)`).
- `fixes.closed_unloaded` and `host.running_code` (#654) already tell whether a merge is loaded; `prs.facts(repo, pr)['files']` already gives a PR's files.
- Raw `task.title` reaches `askpage.create` and `workers.send` subjects at about ten places in `bin/dispatch` (`grep -n task.title bin/dispatch`).

## Interfaces and seams

```python
# dispatcher/fixes.py
def files_named(log: str) -> set[str]:
    """Repo-relative paths in a traceback or message (File "/.../dispatcher/x.py" and bin/dispatch lines), under the code root."""

@dataclass(frozen=True)
class Hold:
    signature: str
    pr: int            # the software-factory PR that changes a named file (0 for a no-file hold on a factory task)
    merge: str | None  # its merge commit once merged
    since: float       # first seen
    seen_after: float | None  # last time the error came back after the merge was loaded

def hold_for(repo: str, failure: Failure, log: str, task, running: str, code_root: Path,
             open_prs: Callable[[], list[dict]]) -> Hold | None:
    """The hold this error gets now, else None (file as before)."""

def decide(hold: Hold | None, now: float, pr_state: str, loaded: bool, seen_again: bool) -> str:
    """'hold' | 'file' | 'drop': pure; the model's actions (ErrorRaised, CapReached, RepeatAfter, QuietAfter in models/tickfix/TickFix.tla)."""

HOLD_MAX = 2 * 24 * 3600     # Q2: 2 days held files anyway
QUIET = 24 * 3600
# state: <state>/held.json next to filed.json

# dispatcher/workers.py
GONE_RUN = re.compile(r'run_not_found|ran in was removed|workspace .* was removed', re.I)
class WorkerGone(OrcaError): ...   # raised by resume() and send() when Orca says the run or workspace is gone

# bin/dispatch
def shown_title(task) -> str   # fmt.clip(fmt.scrub(task.title), 90); every askpage.create title/question and workers.send subject
# tick loop: except workers.WorkerGone -> same path as stage 'gone' (start_pending + ledger.promote), say 'worker-gone', no failed()
# failed(): before fixes.file, fixes.hold_for/decide; 'hold' and 'drop' say fix-held / fix-dropped and file nothing
# dispatcher/weekly.py: a "Gone workers replaced" count from the tick log
```

## Test plan

- `tests/test_dispatch_fixes.py`: `files_named` on a real traceback and on an Orca message (none); `decide` for every model state of `models/tickfix/model.json` (the pure decision function against the model, statechart skill step b), and the four `paths.json` paths replayed; red twins: dropping the cap or the loaded check turns a test red.
- `hold_for` with a fake `open_prs`: an open PR touching `dispatcher/status.py` holds an error whose traceback names it; one touching another file does not; a merged, not loaded PR holds; a loaded one does not.
- `tests/test_dispatch_tick_now.py` (or a new `test_dispatch_gone.py`): a fake `orca` answering `run_not_found` to `run-use` and "ran in was removed" to `send` leads to a fresh worker start and no `gh issue create`.
- One parametrised tick test: titles with `/Users/x/a.py`, `a1b2c3d4e5f`, `#646`, and 200 characters; the tick ends with code 0 for that task and every ask page and send subject passes `fmt.check`.
- `python3 tests/run_all.py` green.

Verification: a formal model, not a user-level run. The hold is a small state machine with a cap and a re-check, where a bug either files dead fixes again or hides a real error for ever; the model checks both rules (`models/tickfix/`, TLC with `proposed.cfg`; `today.cfg` and `nocap.cfg` are the red twins). No screen changes, so no verify skill run.

## Out of scope

- `stable_pane_required` (#807): a separate cause, its own issue.
- A Result return type for format checks (Q4 B).
- Changing which failures are transient or the 24 h per-signature limit (sf#731).

## Risks

- A traceback naming only shared files (`bin/dispatch`) is touched by many PRs, so errors there hold often; the 2-day cap bounds it.
- Orca may change its wording; `GONE_RUN` is tested against the two real messages.

## Deferred

- Nothing deferred. Q2 was not answered on the page; it is built as recommended and shown at Approve spec.

## Open threads

- None.
