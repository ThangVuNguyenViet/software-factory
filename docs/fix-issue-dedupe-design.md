# A fix that just merged is never filed again (sf#654)

A failure the dispatcher files as a `fix` issue is filed once per signature, but the dedupe looks only at open fix issues. When a
fix merges, its issue closes at once, while the dispatcher keeps running the code from before the merge until its next restart. A
repeat of the failure in that gap files a new issue for a failure that is already fixed. This change makes the dispatcher check
whether the merge that closed the matching issue is in the code that raised; if not, it logs the repeat and files nothing.
Size: small (one function in `dispatcher/fixes.py`, its caller in `bin/dispatch`, tests). It builds on this issue.

## Terms

- **fix issue**: the issue the dispatcher files on its own when a run or a tick fails, one per kind of failure (its signature).
  Avoid: bug ticket, incident.
- **running code**: the commit the dispatcher process loaded when it started (`host.LOADED`, else `HEAD` of the code root); it
  changes only when the loop restarts after main moves. Avoid: current version, main.

## Why

6 Dec 2026, from the loop log and GitHub:

- 06:55 UTC: sf#646's grill card was refused (its title named `~/.orca/bots/god/outbox`) and the tick raised; sf#647 filed.
- 07:15:55: PR #651 (merge `8d65d3d`) fixed it; sf#647 closed at 07:15:57.
- 07:16:05: a tick still on the old code raised the same error; `fixes.existing()` found no open match; sf#654 filed at 07:16:07.
- ~07:17:30: the loop restarted on the new code; no #646 error since. `tests/test_dispatch_fmt.py` (the #646 title case) passes on main.

The reported error is fixed. Every fix merge opens the same gap, and each duplicate starts a design session (a model run and an
owner page).

## Locked decisions

### Q1: a repeat right after its fix issue closed (owner, 6 Dec 2026: accepted A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Check the running code: the closing merge not in it means "fixed, not loaded yet", file nothing** | good | good | good | good |
| B. A 15-minute window after the close counts as known | good | mixed | mixed | good |
| C. Reopen the closed issue instead of filing | mixed | poor | mixed | good |

**A.** It decides from a fact (is the fix in the code that ran), not a clock: a fix that really failed gets a new issue the moment
the new code repeats the error, and a slow restart never files a duplicate. B guesses by time (a restart slower than the window
still duplicates; a failed fix inside the window is hidden). C sends a failed fix back to a closed session and loses the record
that the first fix did not work.

### Q2: this issue (owner, 6 Dec 2026: accepted A)

**A. sf#654 becomes the gap fix** (retitled), built and merged as a small change. Rejected: close as a duplicate of sf#647 and keep
the gap.

## Behaviour

In `fixes.file(repo, failure, log, task_id, running=None)`:

1. An open fix issue with the signature: return it, as today (`fix-known`).
2. Else, when `running` is given: the most recent closed fix issue with the same signature (`gh issue list --state closed --label
   fix`, signature mark in the body). Its closing merge commit comes from the PR that closed it (`gh issue view <n> --json
   closedByPullRequestsReferences`, then the PR's `mergeCommit`). When that commit is not an ancestor of `running`
   (`git merge-base --is-ancestor`, a commit unknown to the local clone counts as not loaded), return `(n, False)` and the caller
   logs `fix-not-loaded` with the issue number. Nothing is filed.
3. Otherwise (no closed match, closed by hand with no PR, or the fix is in the running code and failed anyway): file a new issue
   as today.

`bin/dispatch failed()` passes `running=host.LOADED.get(code root) or host._head(code root)` and logs `fix-not-loaded` instead of
`fix-filed` / `fix-known` in case 2.

## Interfaces and seams

```python
# dispatcher/fixes.py
def closed_unloaded(repo: str, failure: Failure, running: str, code_root: Path) -> Optional[int]:
    """The closed fix issue for this signature whose closing merge is not in `running`, else None."""

def file(repo: str, failure: Failure, log: str, task_id: Optional[str], running: Optional[str] = None,
         code_root: Optional[Path] = None) -> tuple[Optional[int], str]:
    """(issue number, 'filed' | 'known' | 'not-loaded')."""

# dispatcher/host.py
def running_code(root: Path = None) -> str:     # LOADED for root, else HEAD
```

`file`'s second return value changes from a bool to a word; its callers in `bin/dispatch` map it to the logged action.

## Test plan

`tests/test_dispatch_fixes.py`, with gh faked as the file already does and real git for the ancestry check:

- a repeat whose matching issue closed by a merge not in the running code files nothing and logs `fix-not-loaded`;
- the same repeat once the running code contains that merge files a new issue;
- a matching issue closed with no PR files a new issue (today's behaviour);
- an open matching issue still returns `known` and never looks at closed issues;
- the 6 Dec replay: #647 closed by `8d65d3d`, running code its parent, the #646 error -> no new issue.

Run `python3 tests/run_all.py` before merging.

Verification: unit tests only. No user-level verification run (no screen or owner flow changes) and no formal model (one
lookup on a rare path, no state machine or concurrency of its own).

## Out of scope

- The original card refusal (fixed by PR #651).
- Restarting the loop faster after a merge.
- `sf-install` tracebacks seen in the same log (separate failure).

## Risks

- The extra gh calls run only when a failure would otherwise file; a gh error there falls back to filing (today's behaviour).
- A PR that closes several fix issues: each is checked on its own; fine.

## Deferred

None.

## Open threads

None.
