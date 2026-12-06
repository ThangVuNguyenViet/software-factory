# sf#638: one failure, one fix issue (stop re-filing a signature closed in the last hour)

Design session for ThangVuNguyenViet/software-factory#638, grilled on 6 Dec 2026 (one round). The merge conflict that raised
the tick (carehub PR #1185) is already fixed on main in `ca1e02d`. This change fixes what is left: why that one failure became
six fix issues (#631, #632, #633, #635, #636, #638). Diagram: `docs/design/sf-638-fix-refile-visual.html`.

Size: small (two functions in `dispatcher/fixes.py`, one test file). One implementor, no tickets.

## Terms

- **fix issue**: a `Fix: ...` issue the dispatcher files itself when a run fails, with the failure's signature in its body.
  Avoid: bug report, incident.
- **signature**: the failure kind plus its message with ids, hashes, numbers and paths taken out (`fixes._plain`); two failures
  with the same signature are the same failure. Avoid: fingerprint, hash.
- **re-file**: a new fix issue opened for a signature whose earlier issue was just closed or folded. Avoid: duplicate bug.

## Why

A dispatcher tick raised on carehub PR #1185's merge conflict (approved:merge, `bin/ship merge` said "Not merged: main conflicts
with ..."). `ca1e02d` (04:42 UTC) now sends a conflict to the PR's implementor once per head, and the loop runs it: carehub#1181
carries `conflict-b47ab00d3bfe: sent`. But between 04:38 and 04:48 the same failure filed six fix issues, each starting a design
session. `fixes.existing()` dedupes against **open** `fix` issues only, so each time a session folded or closed a duplicate
(#631 into #623, #633 closed, #635 and #636 folded into #634), the next failing tick filed it again. #638 itself was filed at 04:48
by a tick still on the old code.

## Locked decisions

### Q1. What #638 delivers: close it as fixed, and stop the re-file for an hour after a close

| Option | User experience | Correctness | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Treat the conflict as fixed by ca1e02d; a signature whose newest fix issue closed less than an hour ago gets a "happened again" comment on that issue and no new issue; after the hour it files as today** | good | good | mixed | good |
| B. Close #638; change no code | poor | mixed | good | good |
| C. Reopen the closed issue (any age) instead of re-filing | mixed | mixed | poor | good |

**Owner: A (accepted the recommendation).** It covers both ways this happened: the loop running old code for a few minutes
after a fix lands, and a session folding a duplicate that the next tick re-files. Weakest axis, risk: a fix that did not work stays
a comment for up to an hour before it is filed again; the hour is short enough that a real recurrence still comes back as an issue.

- B lost: the next fold or close repeats the six-issue burst.
- C lost: a reopened issue goes back into the grill flow, which is how #631 looped; and an old, really fixed issue would be
  reopened by an unrelated later recurrence.

## Routine choices

- **Q2. A merge conflict is never a factory fix, from any merge call (owner: A, accepted).** `fixes.classify()` returns `None`
  for text containing any of `merge.CONFLICT_WORDS`, and `fixes.tick_error()` is not used for it either: the tick log still says
  the error, no fix issue is filed. Best on every axis: a future `merge.run` caller that forgets the catch still never files a
  conflict as a factory failure.

## Verified facts

- `ca1e02d` catches `merge.MergeError` in `tick_task`'s merge step and calls `send_conflict` when `merge.conflict(err)`; the real
  message ("... Not merged: main conflicts with ThangVuNguyenViet/carehub-1181-build in ...") matches.
- `dispatcher/sdlcsync.py` already catches `MergeError` around its own `merge.run`.
- `tick_error()` is transient: a failure files on its second consecutive tick (`failed()` in `bin/dispatch`).
- `host.update_code()` pulls main each loop round, so a few minutes of old code after a merge is expected, not a bug.
- `route.needs_intake()` already skips fix issues (`ca1e02d`), so a fix issue is no longer folded at intake; sessions can still
  fold or close one by hand.

## Interfaces and seams

`dispatcher/fixes.py`:

```python
REFILE_QUIET = 3600   # seconds after a fix issue closes during which its signature only comments on it

def existing(repo: str, failure: Failure) -> Optional[int]:
    """Unchanged: the open fix issue for this signature, else None."""

def recently_closed(repo: str, failure: Failure, now: float, quiet: int = REFILE_QUIET) -> Optional[int]:
    """The newest closed fix issue carrying this signature's mark whose closedAt is within `quiet` seconds of now, else None.
    One gh call: issue list --state closed --label fix --limit 100 --json number,body,closedAt."""

def file(repo: str, failure: Failure, log: str, task_id: Optional[str], now: float = None) -> tuple[Optional[int], bool]:
    """(issue number, filed). Open issue for the signature -> (it, False), as today.
    Else a recently closed one -> one comment on it ("Happened again at <UTC time> (task <task_id>); not re-filed because this
    closed <n> min ago. If it keeps happening after <closedAt + 1h> a new fix issue is filed.\n\n<log tail>") -> (it, False).
    Else a new issue, as today -> (new, True)."""

def classify(text: str, role: str = '') -> Optional[Failure]:
    """As today, but conflict text (any of merge.CONFLICT_WORDS) returns None before any other rule."""
```

`bin/dispatch` `tick()`: where a caught error goes to `failed(...)`, skip filing when `merge.conflict(err)` (the tick-error
fallback `fixes.tick_error(str(err))` otherwise still files it). `failed()` itself is unchanged: `fix-known` is said for both the
open and the recently closed case. Only one comment per signature per closed issue per tick burst is needed: the comment is written
at most once per 10 minutes per issue (check the issue's last comment for the same "Happened again" line within 10 minutes) so a
loop ticking every 30 s does not spam it.

## Test plan

In `tests/test_dispatch_fixes.py`, with `ledger.gh` faked (as the existing tests do):

1. An open fix issue with the signature: `file()` returns it, files and comments nothing (today's behaviour kept).
2. No open issue, a closed one with the signature closed 20 min ago: `file()` returns `(closed number, False)`, posts one comment
   naming the time and the task, creates no issue.
3. Same, closed 2 h ago: a new issue is created.
4. Two failures 30 s apart inside the window: one comment, not two.
5. A closed issue with a different signature closed 5 min ago: a new issue is created.
6. `classify()` on the real carehub text ("bin/ship merge 1185 --commit b47ab00... --repo Braise-Lab/carehub: Not merged: main
   conflicts with ThangVuNguyenViet/carehub-1181-build in services/...") returns `None`.
7. `tick()` with a task whose merge raises that conflict text through a path other than the merge step: no `fix-filed`, an
   `error` action in the log.

`python3 tests/run_all.py` green.

## Out of scope

- The conflict routing itself (done in `ca1e02d`); #638 is built as this spec and closes with its PR.
- PR #1185's conflict itself: its implementor resolves it (already sent).
- Changing the signature (`_plain`) or the transient one-more-tick rule.
- Reopening issues; any change to intake or folding.

## Risks

- A fix that did not work is a comment for up to an hour before a new issue. Accepted by the owner (Q1).
- `gh issue list --state closed --limit 100` misses a closed issue older than the last 100 closed fix issues; within an hour that
  cannot happen at today's rate.

## Deferred

None.

## Open threads

None.
