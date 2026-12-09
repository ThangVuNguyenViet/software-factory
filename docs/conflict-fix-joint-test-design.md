# A conflict fix that joins code carries a joint test (sf#874)

When the merge gate hands an approved PR back because it conflicts with main, the message names each **join** (the conflicted code and the
main PR on its other side), the warm worker writes a **joint test** that runs the two changes together, and `dispatch worker-done` refuses
a conflict fix in code that adds or changes no test. No critic, no model call, and the merge is never blocked. Clean updates stay as they
are, a gap named here. The flow is model-checked in `models/conflict-join/Join.tla`; the checked chart is
[docs/conflict-fix-joint-test-visual.html](conflict-fix-joint-test-visual.html). Decided by the owner on the grill page, 8 Dec 2026
(ADR 0045). Spec approved by the owner on the page, 8 Dec 2026 ("Approve spec", both proposed constraints kept).

Size: small, one ticket (this issue, sf#874), one implementor: a joins reader, two lines in the conflict message, one refusal in
worker-done, tests. Blocked by: none (sf#873 also adds a refusal to worker-done; a text overlap there is an ordinary conflict fix).

## Terms

- **Conflict fix**: the warm worker merging main into an approved PR after the merge gate found a conflict, then pushing a new head that
  merges on the owner's standing Merge. Avoid: rebase, re-build.
- **Join**: a place where the PR's own change and a change main took since meet in a conflict fix: a conflicted hunk in code, named with the
  main PR on its other side. Avoid: overlap, collision.
- **Joint test**: a test that runs the PR's change and the main change it joined together, so a bug born in the merge fails it. Avoid:
  combination test, integration test.
- **Clean update**: GitHub's branch update merging main into a PR with no conflict (ADR 0035). Avoid: auto-rebase.

## Why

From the issue (retro of #662): "PR #669 (#662) was built on #663 (#652), which stayed open ~13 h; main moved and #669 conflicted three
times, each time sent back to build and re-verified ($15.94, 37M tokens), and each merge-with-main hid a real bug (resume guard vs spend cap;
agent merge counted as owner) ... Mistake class: semantic conflicts from merging main; highest level that stops it is a combination test".

## Verified facts (8 Dec 2026)

- #669's base was `main`; its implementor merged #663's open branch by hand (`8a6ac3c6`), so no stack edge held it (ADR 0028 never ran).
- `git show --remerge-diff 31083a9a`: one conflict, `dispatcher/ledger.py`, main's `held` (#702, PR #719) against the branch's
  `spend_usd` (#652). The bug the critic found was in `bin/dispatch`'s resume path, a file with no conflict; fixed red-first in `83c23163`
  (`tests/test_dispatch_resume.py`) and `5de30baf`.
- `a49ee004`: conflicts in `bin/dispatch`, `dispatcher/cards.py`, `dispatcher/ledger.py`, `dispatcher/steps.py`; the critic found an
  agent's merge counted as the owner's; fixed red-first in `ad8cec67` / `18303adc`.
- Both fixes were new red tests: re-running the existing tests on the merged heads passes both bugs.
- Today (main 47feb21): `bin/dispatch#hand_back_conflict` records `conflict-<head12>` and `conflict-fix`; `dispatcher/workers.py#CONFLICT_MSG`
  says "merge origin/main, resolve the conflicts, run the tests and push ... no critic, no critic-decide, no test evidence, no new review
  page"; worker-done skips the test-evidence, review-page and critic-decide refusals when `conflict-fix` is set; `dispatcher/steps.py`
  skips verify for it.
- Research: `docs/research/semantic-merge-conflicts-874.md` (merge queues only re-run tests; Fowler's SemanticConflict; remerge-diff
  names both sides of a conflict).

## Locked decisions

### Q2. A conflict fix that joins code is checked by a joint test, refused at worker-done without one

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Joint test; worker-done refuses a code conflict fix with no new or changed test** | good | mixed | good | good |
| B. The same ask, worker-done only warns | good | poor | mixed | good |
| C. Re-run the tests of the touched area | good | poor | poor | mixed |
| D. Keep today | good | poor | poor | good |

**A**, owner accepted (8 Dec 2026). B: a warning is read after the merge, and the warm worker is the one place the pair is known. C: both
#669 bugs passed every existing test. D: a bug born in the merge ships. A critic on the resolution was the owner's No on sf#736 (7 Dec) and
was not offered again. A's weak spot: the worker chooses the test, and a thin test passes the refusal.

## Routine choices

- Q1 (accepted A): this ticket builds only the check on a conflict fix. The issue's other parts are covered: hold the dependent and update it
  once when the base lands (ADR 0028, 0030, built: `dispatcher/stack.py#merge_waits`, `#upkeep`); #669's hand merge of an open PR's branch
  and a stack taking main only through its base (sf#873 spec, ADR 0044 on its branch); a later fix counts only by reference and only when it
  merged after this PR (sf#809 round 3, q6, folded from sf#872).
- Q3 (accepted A): a clean update gets no joint test and no worker; a known gap (Risks), reopened when a retro finds a bug born in a merge
  with no conflict.

## Interfaces and seams

```python
# dispatcher/joins.py (new)
@dataclass(frozen=True)
class Join:
    path: str                 # the conflicted file
    where: str                # the hunk header's function or class, '' when git names none
    main_side: str            # the main commit on the other side, as "PR #719 (#702)" when it is a merge of a PR, else the short sha + subject

NOT_CODE = (...)              # lockfiles, generated files, migration snapshots and journals, *.md, docs/, plans/ (constraint, kept)

def is_code(path: str) -> bool
def before_merge(repo_dir: str, head: str, main_ref: str) -> list[Join]
    # `git merge-tree --write-tree --name-only --messages <main_ref> <head>` for the files; `git log <merge-base>..<main_ref> -- <file>`
    # for the main PR on the other side. Used by the hand-back, before the worker merges.
def of_merge(repo_dir: str, merge_sha: str) -> list[Join]
    # `git show --remerge-diff <merge_sha>`: each "remerge CONFLICT" file and its hunks, with the >>>>>>> side's commit subject.
def tests_changed(repo_dir: str, old_head: str, new_head: str) -> list[str]
    # test files (tests/, test_*.py, *_test.*, *.test.*, *_spec.*) changed by the non-merge commits in old_head..new_head or by a merge's
    # own resolution (its remerge-diff)

# dispatcher/workers.py
CONFLICT_MSG                  # + "Your change meets main here: <joins>. Write a joint test that runs your change and that PR's together
                              #   (red first when you can); worker-done refuses a conflict fix in code without a new or changed test."
def conflict_message(task, joins=()) -> str

# bin/dispatch
hand_back_conflict(task, why, config, state, seen)   # records 'conflict-joins' (one line per join) from joins.before_merge
worker-done --role build --pr N                      # when task.artifacts['conflict-fix']: joins.of_merge on each merge commit in
                                                     # <conflict head>..<new head>; any join with is_code and no tests_changed ->
                                                     # refused, exit 2, the message names the joins and the test to write
```

The old head is the one in the task's `conflict-<head12>` artifact. A worker-done that cannot read git (no checkout of the PR on this
machine) prints a note and does not refuse.

As built (PR for sf#874): the hand-back also records `conflict-head` (the full sha; the newest `conflict-<head12>` key is the fallback for
an older hand-back) and reads the joins in this machine's checkout of the repo (`~/Workspace/<name>`, after fetching main and
`pull/<n>/head`; no checkout, no joins). `of_merge` recomputes the merge of its two parents with `git merge-tree` (what remerge-diff does
inside), so both readers name a join the same way; `where` is the enclosing class or function of the conflict block (`Task`, `Task.brief`).
The refusal is `bin/dispatch#conflict_fix_problem` over `joins.untested`; the worker passes its checkout with `worker-done --repo-dir`.

## Verification

- **Formal model: yes.** `models/conflict-join/Join.tla` (Mode today/proposed, MaxMain = 2) with rules ConflictJoinTested ("a PR whose
  conflict fix joined its code with main's reaches main only with a test that runs the two together") and CleanJoinTested ("a PR that took
  main's change to the same function without a conflict reaches main only with such a test"). Today breaks both; the proposal holds
  ConflictJoinTested and breaks CleanJoinTested (the accepted gap, Q3); `red-ConflictJoinTested.cfg` breaks its rule; `proposed-conflict-only.cfg`
  is the config the suite checks green. The implementor keeps the `handler:` lines true to the code, runs the statechart handler check, and
  replays `paths.json` through `hand_back_conflict`, `conflict_message` and the worker-done refusal in `tests/test_conflict_join_model.py`,
  with one mutation (drop the refusal) that turns a replay red. Why: a retry loop where the costly bug is a silent one on main.
- **User-level verification run: no.** No screen changes; the owner sees nothing new unless a refusal holds a worker.

## Test plan

- `tests/test_joins.py`, on a git fixture repo that replays `31083a9a`'s shape (main adds a `held` field and its read, the branch adds
  `spend_usd` beside it, main's side merged as "Merge pull request #719"):
  - `before_merge` names `dispatcher/ledger.py`, its class, and "PR #719";
  - after the worker's merge, `of_merge` names the same join;
  - `tests_changed` is empty for a fix that only resolves, and names the test for a fix that adds one;
  - a conflict only in a lockfile, a migration journal or a `.md` file gives joins with `is_code` False.
- `tests/test_dispatch_conflict.py` (or the existing conflict tests):
  - the hand-back records `conflict-joins` and the message names them;
  - worker-done on a conflict fix with a code join and no test change: refused, exit 2, the joins named;
  - with a new or changed test: accepted;
  - a lockfile-only conflict: accepted;
  - a conflict fix whose merge had no conflicts left (main moved again cleanly): accepted;
  - a build that is not a conflict fix: the refusals are unchanged.
- `tests/test_conflict_join_model.py`: TLC on today (both break), proposed (CleanJoinTested breaks), proposed-conflict-only (holds),
  red twin (breaks); the replays and the mutation.

## Constraints

- `dispatch worker-done` refuses a conflict fix whose merge joined code when its new commits add or change no test, naming the joins (owner, 8 Dec 2026, Q2 A).
- The joint-test check never blocks a merge and adds no critic (owner, 8 Dec 2026, Q2 A; sf#736, 7 Dec: no critic on a conflict fix).
- A clean update of main gets no joint test and no worker (owner, 8 Dec 2026, Q3 A).
- Conflicts only in lockfiles, generated files, migration snapshots and journals, and docs (`*.md`, `docs/`, `plans/`) do not count as joins in code (owner, 8 Dec 2026, spec round: kept).
- A worker-done that cannot read the PR's git history notes it and does not refuse (owner, 8 Dec 2026, spec round: kept).

## Out of scope

- Stacks and their upkeep (ADR 0028, 0030; sf#873), the later-fix rule (sf#809), the merge order (ADR 0035).
- A critic on a conflict fix (sf#736).
- Other repos: the refusal runs for every repo's conflict fix, with the same test-file patterns; a repo whose tests live elsewhere is not
  read specially.

## Risks

- **The clean-update gap**: a clean update can still join two changes and reach main untested (CleanJoinTested breaks in the proposal).
  On #669 the bug sat in a file with no conflict, so a same-function signal would not have caught it either.
- A thin joint test passes the refusal.
- A refusal on a conflict that only moved lines (a rename, an import) costs the worker one small test; if this happens often, Q2 B (warn
  only) is the fallback.

## Deferred

None.

## Open threads

None.
