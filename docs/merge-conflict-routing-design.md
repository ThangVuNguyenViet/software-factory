# Route a real merge conflict to the PR's build worker (#634)

When the dispatcher's merge of an approved head is refused because main conflicts with the PR's branch, `merge.run` raises `ConflictError`; `tick_task` catches it, sends the conflict (branch, files, what to do) to the task's build worker once per head, resuming it or starting a fresh build session when it is gone, and files no tick-error Fix issue. The worker resolves and pushes; the next tick merges the new head on the owner's existing Merge. Covers #631, #632, #635 and #636 (all carehub#1185), child of #623. Decision record: ADR 0028. Diagram: `docs/merge-conflict-routing-visual.html`.

Size: small (one PR: `dispatcher/merge.py`, the Merge branch of `tick_task` in `bin/dispatch`, a message in `dispatcher/workers.py`, one sentence in `libexec/ship-merge`, tests). It builds as one ticket, this issue.

## Already on main (ca1e02d, 6 Dec 2026, while this grill ran; #634 was closed as done)

`merge.conflict(err)` spots a conflict by its words; `send_conflict` in `bin/dispatch` sends the conflict text to `task.implementor or task.primary` once per head (`conflict-<head12>: sent`), files no Fix issue, and the owner's Merge stands; `tests/test_dispatch_merge.py::test_a_conflict_with_main_goes_to_the_implementor_once_and_files_no_fix`. That covers the core of Q1 and Q4.

**What the accepted answers still need (the follow-up ticket):**

1. Q1: a head already sent still runs `bin/ship merge` every tick (a temporary worktree and a `git merge` each time) before `send_conflict` sees the key; the Merge branch should check `conflict-<head12>` first and only wait.
2. Q2: the message does not say "do not run the merge command", and `libexec/ship-merge`'s text still tells the worker to run it again; both should say the worker pushes and the dispatcher merges the new head.
3. Q3: a gone implementor gets a `workers.send` it never reads; `workers.choose` should start a fresh build session (briefed with the conflict, promoted) when it is gone.
4. Q4 detail: the conflict text is the 300-character clipped `MergeError`, so a long file list is cut; pass the full stderr to the message.

The rest of this document is the full design; the interfaces below name `ConflictError`, but the follow-up may keep main's `merge.conflict` predicate and add only the four points above.

## Terms

- **Conflict**: the merge refused because main cannot be merged into the PR's branch without a hand-resolved conflict; nothing merged, nothing pushed. _Avoid_: merge failure, tick error.
- **Build worker**: the task's implementor (`Task.implementor`), the session that built the PR and owns its branch. _Avoid_: primary thread, PR worker.
- **ConflictError**: a new subclass of `merge.MergeError` that `merge.run` raises for a conflict, carrying the head, the branch and the conflicting files.

## Why

The owner chose "Route to the worker" (ask 1ddc51658b). Today a conflict is a tick error: every tick retries the same head, hits the same conflict and files or bumps a Fix issue (#631, #632, #635, #636 from one carehub PR), while ship-merge's own message says "the worker that owns PR #1185 resolves the conflict on its branch" and nothing tells that worker.

## Locked decisions

### Q1. The build worker is told once per head

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Once per head: record `conflict-sent: <head>`; same head waits; a new head retries** | good | good | mixed | good |
| B. Every tick | poor | mixed | poor | poor |
| C. Once per task, ever | mixed | poor | poor | good |

**A** (owner accepted, 6 Dec 2026). The conflict cannot change until the head or main moves, and a pushed resolution is a new head that the next tick merges. Weakest axis is risk: if main moves again while the head stays put, a conflict in new files is not re-sent; a worker that never pushes is caught by the stuck-worker path. B is the bug itself. C leaves a second conflict after a resolution unanswered.

### Q2. The dispatcher merges after the worker resolves

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Worker merges origin/main, resolves, tests, pushes; the tick merges the new head** | good | good | good | good |
| B. Worker also runs the merge command | good | mixed | poor | good |

**A** (owner accepted). One merger: the tick's Merge branch is what closes the issue, stops the review session and runs after_merge; a worker-run merge skips them and races the tick. The owner's Merge (`approved:merge`, a label) carries to the resolved head: fixing a conflict never needs the owner (owner rule, `~/AGENTS.md` Delegation). ship-merge's text changes from "then runs the merge command again" to "then pushes; the dispatcher merges the new head".

## Routine choices

- **Q3. A gone or cold worker**: `workers.choose` decides, as for every resume (the implementor is resumed unless gone); a gone implementor is replaced by a fresh build session on the task's machine, briefed from the issue plus the conflict, and promoted with `ledger.promote` like a cold primary (owner accepted A).
- **Q4. Both merge paths**: `gh pr merge`'s "not mergeable" (software-factory and docs-only PRs) raises the same `ConflictError`; files come from `git merge-tree --write-tree --name-only origin/main <head>` in the repo's checkout when one is found, else the message says "GitHub reports a conflict with main" (owner accepted A).

## Verified facts

- `merge.run` raises `MergeError(f'{cmd}: {stderr[:300]}')` on any non-zero exit (`dispatcher/merge.py`).
- The tick's `except (..., merge.MergeError, ...)` in `bin/dispatch` (`tick`) files `fixes.tick_error(str(err))` for every non-gh, non-refusal error; that is where #631-#636 came from.
- `libexec/ship-merge` prints `Not merged: <base> conflicts with <branch> in <f1>, <f2>, .... Nothing merged, nothing pushed, no agent started: the worker that owns PR #<n> resolves the conflict on its branch, then runs the merge command again.. https://github.com/<repo>/pull/<n>` on stderr and exits 1. The 300-character clip cuts the file list on long paths, so the parser reads the full stderr, not the clipped message.
- `Task.implementor` returns the build worker (or, for pre-ADR-0024 tasks, the design session that built). `workers.choose`, `workers.resume`/`workers.send`, `start_pending` and `ledger.promote` already exist; `ledger.record_artifacts` stores per-task facts in the workers block.
- `approved:merge` is a label; a new head keeps it, so the tick's `steps.Merge` fires again on the resolved head with no owner step.

## Interfaces and seams

```python
# dispatcher/merge.py
class ConflictError(MergeError):
    def __init__(self, head: str, branch: str, files: tuple, text: str): ...
    # str(err) stays the one-line message the loop log shows

CONFLICT = re.compile(r'Not merged: (?P<base>\S+) conflicts with (?P<branch>\S+) in (?P<files>.+?)\. Nothing merged')
NOT_MERGEABLE = re.compile(r'not mergeable', re.I)

def conflict_of(stderr: str, head: str, repo: str) -> Optional[ConflictError]:
    """The ConflictError a merge command's stderr reports, else None. gh's 'not mergeable' gets its files from git merge-tree
    when the repo's checkout is found (machines/sync config), else files=()."""

def run(repo, number, head, docs_only):      # unchanged signature
    ...
    if done.returncode:
        raise conflict_of(done.stderr or done.stdout, head, repo) or MergeError(...)
```

```python
# bin/dispatch, tick_task, the steps.Merge branch
elif isinstance(act, steps.Merge):
    if task.artifacts.get('conflict-sent') == task.head:
        say(task, 'wait', why='main conflicts; sent to the build worker, waiting for a new head')
        return 0
    ledger.require_merge_allowed(task, task.docs_only)
    try:
        merge.run(...)
    except merge.ConflictError as err:
        task = send_conflict(task, err, config, state)   # resume or fresh start, then record_artifacts({'conflict-sent': head, 'conflict': text})
        say(task, 'conflict', head=task.head, files=len(err.files), to=<dispatch id>)
        return 0
    ...
    # after a successful merge: record_artifacts({'conflict-sent': None, 'conflict': None})

def send_conflict(task, err, config, state) -> Task:
    """workers.choose on task.implementor: 'resume' -> workers.send(ref, f'{task.id}: main conflicts', <brief file>);
    'fresh' or gone -> start_pending(task, 'build', task.step, machine, cold=True) + ledger.promote, with the conflict in its brief."""
```

```python
# dispatcher/workers.py
def conflict_message(task: Task, err) -> str:
    """'main conflicts with <branch> in <files>. Merge origin/main into <branch>, resolve, run the tests, push. Do not run the merge
    command: the dispatcher merges your new head on its next tick with the owner's Merge.' with the PR link and task id."""
# _message(task, step, role) appends it when task.artifacts has 'conflict' and the head is still the conflicting one (fresh start brief).
```

```text
# libexec/ship-merge, the Refused text and the ledger note
... the worker that owns PR #<n> resolves the conflict on its branch and pushes; the dispatcher merges the new head.
```

## Test plan

Tests use the real message text from #631 as the fixture (the carehub#1185 stderr, unclipped).

- `tests/test_dispatch_merge.py` (`MergeConflict`):
  - the real `bin/ship merge` stderr makes `merge.run` raise `ConflictError` with branch `ThangVuNguyenViet/carehub-1181-build` and the three files;
  - a gh "not mergeable" stderr raises `ConflictError` (files from a stubbed merge-tree; empty when no checkout);
  - any other non-zero exit is still a plain `MergeError`;
  - a tick whose merge conflicts sends one message to the build worker, records `conflict-sent` = head, files no Fix issue (`fixes` untouched, no `gh issue create`), and leaves the task at the merge step;
  - a second tick on the same head runs no merge and sends nothing;
  - a tick on a new head retries the merge; on success the task finishes and `conflict-sent` is cleared; on a new conflict one new message is sent;
  - a gone implementor gets a fresh build session whose brief carries the conflict, promoted as primary; a warm one is resumed (no new session);
  - the message tells the worker to push and not to run the merge command.
- `tests/test_ship_merge.py`: the conflict text says the dispatcher merges the new head (update the asserted string).
- `python3 tests/run_all.py` green.

## Out of scope

- Resolving conflicts automatically (no model call in the workflow; owner, 2 Dec 2026).
- Re-sending when main moves while the head stays the same (Q1's accepted risk).
- Fix-issue dedupe in `dispatcher/fixes.py` (why one conflict filed four issues despite a shared signature): separate, and moot for conflicts once they no longer reach `fixes`.
- Closing #631/#632/#635/#636 beyond what the dispatcher already folded.
- carehub#1185's own conflict: its worker gets the message the first tick after this merges.

## Risks

- The parser depends on ship-merge's wording; a test pins it against the real text, and ship-merge and the parser change in the same PR.
- A fresh session resolving without the build context may resolve wrongly; ship merge runs the gate on the new head before merging.
- A worker that never pushes leaves the task waiting; the stuck-worker path and the waiting log line show it.

## Deferred

None.

## Open threads

None.
