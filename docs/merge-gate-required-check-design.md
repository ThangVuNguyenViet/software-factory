# The merge gate reads the required CI check before any merge (sf#878)

For a repo that names a required check (carehub: "CareHub required checks"), the dispatcher merges a PR only when that check is green on the head that merges. Running or briefly queued waits; a check whose jobs ran and failed goes back to build, before the owner's page opens when it is seen first; a check that cannot go green because nothing runs it (queued 30 minutes, or its jobs cancelled without running) is CI down, said once, and the merge waits for a runner or the CI fallback (sf#787), whose result arrives as a GitHub commit status of the same name; after 4 hours of CI down a one-question page asks the owner whether to merge without the check. The owner's Merge stands through a fix of a failed check. Docs-only PRs do not read the check. A UI PR's baseline commit is pushed on the owner's Merge and waits for its own check. This rebuilds sf#805's PR #817 on today's `gh pr merge --merge` (sf#782) and fixes what it left open. Visual: [the checked flow](merge-gate-required-check-visual.html) (today: [merge-gate-required-check-today.html](merge-gate-required-check-today.html)). ADR 0044. Research: [docs/research/required-checks-merge-bots-261208.md](research/required-checks-merge-bots-261208.md).

Size: medium, one ticket (this issue). It is built from #878 by one implementor; #817 and #805 are closed as replaced by #878.

## Terms

- **Required check**: the one CI check a repo names as its merge condition (`dispatcher.yaml` `required_checks`). _Avoid_: status, build, CI passing.
- **CI down**: the required check cannot go green because nothing runs it: it (or the jobs it sums up) sat queued 30 minutes with no runner, or the jobs were cancelled or timed out without a step running. _Avoid_: failed check, red.
- **Baseline commit**: the commit that makes a UI PR's reviewed after-screens the screen baseline, pushed on the PR branch after the owner's Merge. _Avoid_: golden update.

## Why

Owner, 7 Dec 2026 (grill of carehub#1240, Q3): "the merge waits until CareHub required checks are green on that head, and a queue that does not start is reported". Owner, 8 Dec 2026, drift decisions page, decision 3: yes, the merge gate reads the repo's required CI check on the PR head before any merge.

carehub PR #1199 merged on 7 Dec at 03:38 UTC on the owner's Merge while its three checks sat queued since 03:17 (Blacksmith runners down); "CareHub required checks" never existed on head 418af3604, main broke (carehub#1240) and every release was refused. The dispatcher's merge reads no check, and GitHub Free gives a private repo no branch protection (403), so the dispatcher is the only gate. PR #817 (sf#805) added the read but was built on the retired `bin/ship merge`, counts every non-green result as failed, and still merged a UI PR's baseline head unchecked.

## Locked decisions

### 1. Jobs that never ran are CI down, not a failed check (owner, 8 Dec 2026: accepted Q1 A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. CI down: read the jobs the required check sums up; cancelled or timed out with no step run is CI down; only a job that ran and failed goes back to build** | good | good | good | good |
| B. Failed: any non-green result goes back to build (PR #817) | poor | poor | mixed | poor |

B lost: carehub #1241 and #1192 had their jobs cancelled by GitHub after a day queued, and the summing check reported FAILURE; under B each would go back to its build worker every day of an outage that a worker cannot fix (the model's NoBuildRoundForCIOutage breaks in 3 steps). A job that ran and hit its 30-minute limit (a step ran) still counts as failed.

### 2. The baseline commit waits for its own check (owner, 8 Dec 2026: accepted Q2 A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Push the baseline commit on the owner's Merge, wait for that head's check, then merge** | mixed | good | good | mixed |
| B. A baseline-only head carries its parent's green check | good | mixed | mixed | good |
| C. Push the baseline when the review page opens | good | poor | poor | good |

A keeps "green on that head" with no exception; a UI PR merges one CI run (10 to 20 minutes) after the Merge. B lost: a written exception, and a test that reads the baseline images could break unseen. C lost: a Send back leaves unapproved screens on the branch.

### 3. The CI fallback posts a commit status (owner, 8 Dec 2026: accepted Q3 A)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The fallback posts a GitHub commit status named after the required check on that head** | good | good | good | good |
| B. The fallback writes a record on the dispatcher's task | mixed | mixed | mixed | good |

A: the gate reads only GitHub; the PR's check list shows the result and its log link; carehub's own merge command honours it. B lost: a second read path, invisible on the PR. sf#787's build worker is told this seam.

## Routine choices

- The required check's name lives in `dispatcher.yaml` `required_checks` (repo -> check name); carehub is the only entry. A repo with no entry merges as today.
- The rebuild starts a fresh branch from main and reuses PR #817's `required_check` reader, tests and model where they fit; #817 and #805 are closed as replaced by #878.
- A docs-only PR merges without reading the required check, as today (owner, 8 Dec 2026: Q7 B, "Drop").
- The check is read on the head GitHub reports for the PR; a head that differs from the task's head is a wait ("GitHub has not said yet"), read again next tick.
- A failed check after the owner's Merge keeps his Merge: the build worker fixes it and the fixed head merges once its check is green, with no new page (owner, 8 Dec 2026: Q6 B, "Drop").
- After 4 hours of CI down on a PR with the owner's Merge, one one-question page (`bin/dispatch ask`) asks: merge without the check (recommended: wait) or keep waiting. His "merge without the check" is recorded on the task (`ci-unchecked-<head>`, his words) and the merge runs on that head only; a new head reads its check again (owner, 8 Dec 2026: Q5 B, "Drop": "after 4 hours of CI down, a one-question page asks you whether to merge without the check").
- The build worker sent back for a failed check gets the failed job's name and log link, and "a flake is rerun, never handed to the owner".
- The 30 minutes count from GitHub's queue time, or from when the dispatcher first saw the head unsettled, whichever is earlier; a head with no checks at all counts from that first sight.
- "CI down" is said once per head on the waiting list and in the tick log (check, minutes, link) and recorded as `ci-down-<head>` on the task for the fallback; it goes when the check turns green or failed.

## Verified facts

- carehub `.github/workflows/pr-checks.yml`: on `pull_request` to main, no path filter, `concurrency: cancel-in-progress`; jobs Typecheck and changed tests, Lint, Browser journey on `vars.CAREHUB_RUNNER || blacksmith-4vcpu-ubuntu-2404`; "CareHub required checks" `needs` all three, `if: always()`, on `ubuntu-latest`, exits 1 unless every result is `success`.
- 8 Dec 2026 07:15 UTC: carehub #1288, #1167, #1166 have all three jobs QUEUED (since 7 Dec 12:05, 8 Dec 07:11, 04:37) and no required check yet; #1241 and #1192 have the three jobs COMPLETED CANCELLED and "CareHub required checks" COMPLETED FAILURE.
- carehub's own `scripts/ship/merge.mjs` (carehub#1247) refuses a head without the required check green and exits 3 ("CI is down") for checks queued 30+ minutes with no runner; the dispatcher never calls it.
- `dispatcher/merge.py` on main: `run()` promotes the baseline (`promote_baseline`, pushes a commit), waits up to ~20 s for GitHub to show it, then `gh pr merge <n> -R <repo> --merge` at once.
- Peer tools (research): no tool reuses an old head's result; queues time out a check that never starts; an external CI satisfies a required check by posting a commit status of the same name.

## Interfaces and seams

```python
# dispatcher/steps.py
class Config:
    required_checks: dict = None      # repo -> required check name (dispatcher.yaml required_checks)

# dispatcher/merge.py
CHECKS_WAIT = 'waits for its required check'      # never a quiet wait
CHECKS_FAILED_NOTE = 'required check failed'
QUEUE_DOWN_SECONDS = 30 * 60

def required_check(rollup: list, name: str, now: float, seen: float | None = None) -> tuple[str, str]:
    """(verdict, why) for the head's statusCheckRollup. Verdicts: 'green', 'failed', 'wait', 'down'.
    The newest run (or commit status) named `name`: SUCCESS -> green. Not green: read the jobs it sums up (the other check runs of
    the same workflow run, or all others when `name` is a commit status): any that ran and ended FAILURE/TIMED_OUT with a step
    started -> failed; all failures being CANCELLED/TIMED_OUT/STALE with no step run -> down. IN_PROGRESS -> wait.
    Not created yet: others running -> wait; queued (it, the others, or no checks since `seen`) < 30 min -> wait, else down."""

def run(repo, number) -> None:                      # the merge only; the baseline promotion moved out of it (below)
def promote_baseline(repo, number) -> dict:        # called by the gate on the owner's Merge for a UI PR, once per approved head

# bin/dispatch
def required_checks(task, config, state) -> tuple[Task, str, str]:
    """(task, 'green'|'handed'|'wait'|'down', why). 'handed': moved back to build this tick (rework round, the owner's Merge kept: Q6 B);
    'down': said once per head, recorded as ci-down-<head> for sf#787."""
def pre_merge_check(...):   # clean -> required_checks; a failed check goes back before the page opens
def tick_task(...):         # merge-gate with Merge: UI PR and no baseline on this head -> promote_baseline, wait;
                            # then required_checks; 'green', or 'down' with ci-unchecked-<head>, reaches merge.run
                            # (docs-only PRs skip required_checks)
CI_DOWN_ASK_SECONDS = 4 * 3600  # CI down this long on a PR with the owner's Merge -> one ask page per head

# dispatcher/workers.py
def checks_message(task) -> str:     # the build brief for a failed required check: the job, its log link, "a flake is rerun"
```

Seam with sf#787: the fallback posts `POST /repos/{repo}/statuses/{sha}` with `context` = the required check's name, `state` success|failure, `target_url` its log. `required_check` treats a commit status of that name like a check run of that name; when both exist, the newest wins.

## Test plan

- `tests/test_merge_checks.py` (from #817): PR #1199 at its merge waits; queued 30 minutes is down; green other checks without the required one never merge; running waits however long; a commit status of the name counts. New: #1241's real rollup (jobs CANCELLED, required FAILURE) is `down`, not `failed`; a job that ran and failed with the required FAILURE is `failed`; a newer success status from the fallback over a failed run is `green`.
- `tests/test_dispatch_merge.py` (RequiredCheckGate, from #817, rebased on `gh pr merge`): an approved PR with queued checks merges only once green; a failed check goes back to build and the fixed head merges once green with the owner's Merge kept; a failed check before the Merge goes back before the page opens; CI down is said on the first tick only; a docs-only PR merges without reading the check; a repo without an entry merges as today. New: CI down for 4 hours on an approved PR opens one ask page (not before, not twice for a head); his 'merge without the check' merges that head; a new head after it reads its check again. New: a UI PR's Merge pushes the baseline commit and the merge waits for that head's check; the jobs-cancelled case says CI down and moves nothing to build.
- Formal model: `docs/models/required-check/RequiredCheck.tla` gets handler lines for the real functions and a test that runs TLC on `proposed.cfg` (all four rules hold), `today.cfg` (NoMergeWithoutGreenCheck breaks: merged neither green nor on his word), `pr817.cfg` (NoBuildRoundForCIOutage breaks) and the red twins; `statechart handlers` passes on the PR head; every path in `paths.json` of the proposed config replays through `bin/dispatch` with the fake gh's status rollup; a mutation (the merge ignores a non-green verdict) turns replays red.

Verification: a formal model (the statechart above, run in the suite), because the gate is a retry loop over a changing outside state where a wrong turn merges broken code or bounces work forever. No user-level verification run: the only visible change is a waiting-list line that reuses the existing wait line's rendering. A live check after merge: the next carehub PR at the gate waits and shows "CI down" while the runners are down.

## Constraints

- A PR of a repo that names a required check merges only when that check is green on the head that merges, docs-only PRs and the owner's 4-hour answer aside (owner, 7 Dec 2026: "the merge waits until CareHub required checks are green on that head"; 8 Dec 2026, decision 3: yes).
- A check queued 30 minutes with no runner, or whose jobs were cancelled without running, is CI down, said once per head (owner, 7 Dec 2026: "a queue that does not start is reported"; 8 Dec 2026: accepted Q1 A).
- After 4 hours of CI down on a PR with the owner's Merge, a one-question page asks him whether to merge without the check; his yes merges that head only (owner, 8 Dec 2026: Q5 "Drop" the no-time-limit line, picking "after 4 hours of CI down, a one-question page asks you whether to merge without the check").
- A UI PR merges one CI run after the owner's Merge, because its baseline commit waits for its own check (owner, 8 Dec 2026: accepted Q2 A).
- A failed required check after the owner's Merge keeps his Merge; the fixed head merges once its check is green (owner, 8 Dec 2026: Q6 "Drop", picking "your Merge stands; the fixed head merges once its check is green").
- A docs-only PR merges without reading the required check (owner, 8 Dec 2026: Q7 "Drop", picking "docs-only PRs merge without reading the check").
- Only repos listed in `dispatcher.yaml` `required_checks` are gated; today that is Braise-Lab/carehub alone (owner, 8 Dec 2026: Q8 "Keep: carehub only, others added by name").

## Out of scope

- The CI fallback itself (sf#787): running the checks on our machines and posting the status.
- Bringing carehub's Blacksmith runners back or moving its CI to GitHub's runners.
- Pinning the merge to a head (owner, 7 Dec 2026: never pinned).

## Risks

- While carehub's runners stay down and sf#787 is not built, no carehub PR merges on its own (five are waiting today); the CI-down line makes that visible, and after 4 hours the ask page lets the owner merge one without the check, with the #1199 risk that brings.
- `gh pr merge` is not pinned: a push in the seconds between the green read and the merge merges an unread head. The gate reads the head right before the merge; the window is a few seconds.
- A summing job named differently in another repo needs its own entry; the jobs-it-sums-up read assumes one workflow run per head.

## Deferred

None.

## Open threads

None.
