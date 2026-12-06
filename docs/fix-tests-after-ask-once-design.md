# sf#693: four fix-issue tests red on main after the ask-once rule

Summary: four tests in `tests/test_dispatch_fixes.py` fail on main (`AssertionError: 0 != 1`). They are sf#654's tests ("a repeat of a failure whose fix merged but is not loaded files nothing", PR #671, merged 6 Dec 15:45). Eight hours later PR #666 (sf#656, owner 6 Dec 2026) merged the ask-once rule: the first stop report with no Waiting note asks the worker, and only a second silent stop files the fix issue. sf#654's shared helper `filed_once` still sends one silent stop and expects a fix issue, so it now gets the ask and no issue. Each PR was green against the main it was tested on; together they are red. The dispatcher's code is right; the test helper is stale. Size: small, one PR, one line of test, built from this doc.

## Terms

- **Silent stop**: Orca's report that a worker's turn ended without worker_done, with no Waiting note from that worker. _Avoid_: crash, failure.
- **Ask-once**: the first silent stop of a worker asks it "waiting, done or stuck?"; a second silent stop files the fix issue (sf#656). _Avoid_: retry.

## Why

Main is red on four tests, so every PR's test pass names them as "also fails on main", which hides a real red behind known ones (found while building sf#657, PR #690; reproduced on a clean copy of main, c8a5beb).

## Verified facts

- `python3 -m unittest tests.test_dispatch_fixes` on c8a5beb: 44 run, 4 fail, all in `filed_once` (line 149).
- `test_worker_ended_without_worker_done_files_one_issue_and_a_repeat_none` (updated by #666) already sends two silent stops before it expects one issue; `filed_once` was not updated.
- With `filed_once` sending the stop twice, all 44 tests pass (checked locally, change reverted).
- After the issue is filed, a repeat goes straight to the fix-issue rules (the asked record lasts 6 hours), so the four tests' later single repeats are correct as written.

## Decisions

- Q1, the fix (owner accepted, 6 Dec 2026): `filed_once` sends the silent stop twice, with the same `# sf#656` comment the other tests carry. Rejected: changing the dispatcher (it would undo the owner's ask-once rule); switching the four tests to another failure kind (every kind that files has its own first step, e.g. ENOTFOUND resumes once, and the tests are about the silent-stop repeat seen on 6 Dec).
- Q2, guarding against two green PRs making main red: nothing new; the next PR's test pass finds such a red and files it (owner accepted the recommendation, 6 Dec 2026). A post-merge suite run is the upgrade if it recurs.
- Q3: spec approved by the owner on the grill page, 6 Dec 2026.

## Interfaces and seams

```python
def filed_once(self):
    self.started()
    self.escalate(NO_DONE)          # sf#656: the first silent stop asks the worker once
    self.escalate(NO_DONE)
    self.assertEqual(len(self.fixes()), 1)
    return self.fixes()[0]['number']
```

## Test plan

- `python3 -m unittest tests.test_dispatch_fixes`: 44 pass.
- `python3 tests/run_all.py`: green, naming any failure that also fails on main.

No verification skill run (no screen or user flow changes) and no formal model (a test helper changes, no state rule).

## Out of scope

- Any change to the ask-once rule or the fix-issue dedupe rules.
- A merge queue or post-merge test run, unless the owner picks it in Q2 (then it is filed as its own ticket).

## Risks

- None for the product: only a test changes.
