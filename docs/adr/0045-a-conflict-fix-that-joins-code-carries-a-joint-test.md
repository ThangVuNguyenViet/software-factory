# 0045. A conflict fix that joins code carries a joint test

Date: 2026-12-08. Decided by: the owner, on the sf#874 grill page (round 1, all three recommendations accepted, 8 Dec 2026). Amends the
conflict-fix message of sf#736 (7 Dec 2026: "a conflict fix gets no critic"), which stands.

## Context

PR #669 (#662) was approved three times and bounced three times with "merge conflict with main". Each merge with main hid a real bug: in
`31083a9a` the conflict was main's `held` field (#702, PR #719) against the branch's `spend_usd` (#652) in `dispatcher/ledger.py`; the text
resolution kept both, but main's resume path in `bin/dispatch` did not know the spend cap, so a lost worker over the cap was resumed. In
`a49ee004` an agent's merge with its own message counted as the owner's. Both fixes were new red tests: no test on the branch or on main
failed before them, so re-running the tests on the merged head would have merged both. The conflict-fix critic caught them; since 7 Dec a
conflict fix gets no critic (sf#736, owner: "the cap IS PER PR"; "it's that simple").

## Decision

- When the merge gate hands a PR back for a conflict, the message names each **join**: the conflicted code file (and function, from the
  hunk header) and the main PR on its other side, read with `git merge-tree` before the worker starts.
- The worker writes a **joint test**: one that runs the PR's change and the joined main change together.
- `dispatch worker-done` on a conflict fix reads the joins from the pushed merge (`git show --remerge-diff`) and refuses when a join is in
  code and the commits since the conflicted head add or change no test file. The refusal names the joins. The merge is never blocked.
- A **clean update** (GitHub's branch update, ADR 0035) gets no joint test and no worker: a known gap, reopened when a retro finds a bug
  born in a merge with no conflict.
- No critic on a conflict fix (sf#736 stands).

## Rejected

- **Only warn at worker-done**: the warm worker is the one place the pair is known; a warning is read after the merge.
- **Re-run the tests of the touched area** (the issue's text): both #669 bugs passed every existing test.
- **Keep today**: a bug born in the merge ships; on #669 one resumed a worker past the spend cap.
- **A critic reading only the resolution**: the owner's No on sf#736 (7 Dec 2026), not offered again.
- **Send a clean update that touches the same function to the worker**: a build round each time main moves under a PR on a hot file, and
  it would not have caught #669, whose bug sat in a file with no conflict.

## Consequences

- One more refusal at worker-done for a conflict fix in code; conflicts only in lockfiles, generated files, migration snapshots and
  journals, or docs pass as before.
- The joint test is the worker's judgement: a thin test passes the refusal. The refusal makes the pair explicit; it cannot prove the test.
- Model: `models/conflict-join/Join.tla` (Today breaks both rules; the proposal holds ConflictJoinTested and still breaks CleanJoinTested,
  the gap above; the red twin breaks ConflictJoinTested).
