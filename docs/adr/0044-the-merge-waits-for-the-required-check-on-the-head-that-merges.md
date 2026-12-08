---
status: accepted
date: 2026-12-08
decided-by: owner (drift decisions page, 8 Dec 2026, decision 3: yes; grill #878, 8 Dec 2026: accepted Q1 A, Q2 A, Q3 A; Approve spec with Q5 B, Q6 B, Q7 B, Q8 A)
---

# The merge waits for the required check on the head that merges

carehub PR #1199 merged on 7 Dec 2026 at 03:38 UTC on the owner's Merge while its three checks sat queued (Blacksmith runners down), so "CareHub required checks" never existed on head 418af3604 and main broke (carehub#1240). The dispatcher's merge (`dispatcher/merge.py#run`, `gh pr merge <n> --merge` since sf#782) reads no check. GitHub Free gives a private repo no branch protection, so the dispatcher is the only gate. sf#805's PR #817 added the check read but was built on the retired `bin/ship merge` and counts every non-green result as failed.

**Decision.** For a repo that names a required check (`dispatcher.yaml` `required_checks`), the dispatcher merges only when that check is green on the PR head that merges. Running or queued under 30 minutes waits. A failed check (a job that ran and failed) goes back to build, before the owner's page opens when it is seen first.

**Q1, A: jobs that never ran are CI down, not a failed check.** carehub's "CareHub required checks" runs on GitHub's own runner and fails when any job it sums up did not pass. When GitHub cancels jobs after a day in the queue (carehub #1241, #1192 on 8 Dec), the summing check reports failure. The gate reads the jobs it sums up: cancelled or timed out with no step run is CI down (said once per head, the merge waits); only a job that ran and failed sends the PR back to build.

**Q2, A: the baseline commit waits for its own check.** A UI PR's baseline commit is pushed as soon as the owner clicks Merge; the merge then waits for that head's required check to go green, one CI run later.

**Q3, A: the CI fallback posts a commit status.** sf#787's fallback, when it runs a repo's checks on our machines, posts a GitHub commit status named after the required check on that head (green or failed, with a link to its log). The gate reads only GitHub.

**Approve spec, 8 Dec 2026.** Q5 B: after 4 hours of CI down on a PR with his Merge, a one-question page asks the owner whether to merge without the check; his yes merges that head only. Q6 B: a failed check after his Merge keeps his Merge; the fixed head merges once green. Q7 B: a docs-only PR merges without reading the check. Q8 A: only repos listed in `required_checks` are gated (carehub today).

**Rejected.** Counting every non-green result as failed (PR #817): a runner outage becomes a daily build round the implementor cannot fix. Carrying a green check over a baseline-only head: an exception to "green on that head". Pushing the baseline when the page opens: a Send back leaves unapproved screens on the branch. A dispatcher-side record of the fallback's result: a second read path, invisible on the PR.

**Checked.** `docs/models/required-check/RequiredCheck.tla`: the proposed config holds NoMergeWithoutGreenCheck (merged only on a green check on that head, or on the owner's word while CI is down), MergedOnlyOnMerge, NoBuildRoundForCIOutage and CIDownSaidOnce (33 states). Today's config breaks NoMergeWithoutGreenCheck in 3 steps; PR #817's config breaks NoBuildRoundForCIOutage in 3 steps and NoMergeWithoutGreenCheck in 4 (the baseline head).
