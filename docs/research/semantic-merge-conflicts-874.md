# A merge with main that joins two changes (sf#874)

Date: 2026-12-08. For the sf#874 design session. Builds on `docs/research/merge-conflict-loops-261207.md` (sf#736) and, on its
branch, `docs/research/stacked-pr-own-change.md` (sf#873).

## What happened on PR #669 (verified from git and GitHub)

- PR #669 (#662) had base `main`, not #663's branch. Its implementor merged #663's open branch into it by hand
  (`8a6ac3c6 Merge branch 'ThangVuNguyenViet/software-factory-652-build'`), so no stack edge existed and ADR 0028 never held it.
- #669 was approved three times and bounced three times with "merge conflict with main" (comments on #662).
- `31083a9a` (merge of main): `git show --remerge-diff` shows one conflict, in `dispatcher/ledger.py`: main's `held` field (#702,
  PR #719) against the branch's `spend_usd` (#652). The text resolution kept both. The bug was elsewhere, in `bin/dispatch`: main's
  resume path did not know the spend cap, so a lost worker over the cap was resumed. Found by the critic on that head; fixed red-first in
  `83c23163` (new test in `tests/test_dispatch_resume.py`) and `5de30baf`.
- `a49ee004` (merge of main): conflicts in `bin/dispatch`, `dispatcher/cards.py`, `dispatcher/ledger.py`, `dispatcher/steps.py`. The
  critic found that an agent's merge with its own message counted as the owner's; fixed red-first in `ad8cec67` / `18303adc`.
- Both fixes were red-first: no test on the branch or on main failed before them. Running the existing tests on the merged head would not
  have caught either bug.
- #663 is still open on 8 Dec (rescoped; its own redo is PR #885 for #879).

## What the factory does today (main at 47feb21)

- A conflict at the merge gate goes back to the warm worker with `dispatcher/workers.py#CONFLICT_MSG`: merge origin/main, resolve,
  "run the tests and push", worker-done. "A conflict fix is no change (owner, 7 Dec 2026): no critic, no critic-decide, no test evidence,
  no new review page." Verify is skipped for a conflict-fix head (ba08289). Decided on sf#736: "the cap IS PER PR"; "it's that simple".
- Before that, ADR 0035 asks GitHub to update the branch with main (`PUT /pulls/<n>/update-branch`); a clean update merges with no worker
  and no test run.
- Already covered elsewhere, not re-decided here:
  - a ticket with an open blocker waits at the merge gate, and a stacked PR is retargeted and told to merge main when its base lands
    (ADR 0028, 0030, `dispatcher/stack.py#merge_waits`, `#upkeep`);
  - a stacked branch takes main only through its base, and a merge of another open PR's branch is refused at worker-done (sf#873 spec,
    8 Dec, ADR 0044 on its branch);
  - a "later fix" counts only by reference and only when it merged after the task's PR (sf#809 round 3, q6, folded from sf#872).

## What others do

- Merge queues (GitHub merge queue, bors' "not rocket science rule", Mergify) test the merged result before it lands; they only re-run
  tests (sources in `merge-conflict-loops-261207.md`). On #669 that would have merged both bugs: the tests were green.
- Semantic merge conflicts are the known blind spot of text merges: Martin Fowler, "SemanticConflict"
  (https://martinfowler.com/bliki/SemanticConflict.html): two changes that merge cleanly as text can still break each other; his answer
  is self-testing code that exercises the combination, plus integrating often.
- The conflict itself marks where two changes meet: `git show --remerge-diff <merge>` (git 2.36+) prints each conflicted hunk with the
  commits on both sides (here PR #719 against the branch), which names the two changes a joint test has to run together.
