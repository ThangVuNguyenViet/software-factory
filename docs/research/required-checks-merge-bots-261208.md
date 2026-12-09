# How merge bots and queues treat a required CI check

Read 2026-12-08. Cases 1-6 as in the question. n/d = not documented in pages read.

## GitHub branch protection
Sources: [protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches), [troubleshooting](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/troubleshooting-required-status-checks), [status checks](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/collaborating-on-repositories-with-code-quality-features/about-status-checks)
1. Blocks: shows "Expected / Waiting for status to be reported". A workflow skipped by path/branch filter leaves the check "Pending" and blocks.
2. No timeout documented; it stays pending.
3. Passing = `success`, `skipped`, `neutral`. Failure/timeout/action-required "usually means someone must review"; `cancelled`/`stale` n/d.
4. Must pass on the latest head SHA; earlier commits don't count. "Require up to date" (strict) forces a new run after base moves.
5. No rerun.
6. Both accepted; same name means both must pass. A check can be pinned to a GitHub App. Anyone with write access can post a status via API, so external CI works.

## GitHub merge queue
Sources: [managing-a-merge-queue](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue)
1. CI must trigger on `merge_group`, otherwise "the required status check will not be reported" and the merge fails.
2. "Status check timeout" setting: how long to wait before assuming checks failed. PR is removed and the reason is shown on its timeline.
3. n/d for the queue (presumably the branch-protection rule).
4. Checks run again on a temporary `main/pr-N` branch (PR + latest base + PRs ahead).
5. No auto-rerun; optional "last PR in group must pass" tolerates intermittent failures.
6. n/d.

## Mergify
Sources: [conditions](https://docs.mergify.com/configuration/conditions/), [lifecycle](https://docs.mergify.com/merge-queue/lifecycle/), [file format](https://docs.mergify.com/configuration/file-format/)
1. `check-success=X` stays false until it exists; pending checks wait.
2. `checks_timeout` (default `auto` = P95 of recent CI runtime; min 60 s; `null` = wait forever; `auto` applies no timeout until ~20 runs). On expiry the PR is dequeued.
3. Separate attributes: `check-success` (success only), `check-neutral`, `check-skipped`, `check-stale`, `check-timed-out`, `check-pending`, `check-failure` (includes cancelled, timed out, action required). A cancelled check before any verdict dequeues with `checks-interrupted`; requeue with `@mergifyio queue`.
4. Queue tests a draft PR on a temp merge commit, so fresh CI. A base commit landing outside the queue resets all batches.
5. `max_checks_retries` (default 0) recreates the draft PR for a fresh CI run.
6. Statuses and checks both work; for statuses only the latest per context counts.

## bors-ng / homu
Sources: [bors-ng](https://bors.tech/documentation/getting-started/), [homu cfg](https://github.com/rust-lang/homu/blob/master/cfg.production.toml)
- bors-ng 1/3: `status` in `bors.toml` lists the statuses that must pass on the staging merge commit; missing or other conclusions n/d. 2: `timeout_sec`, default 1 h (outcome message n/d). 4: always re-tested on `staging`. 5: `bors retry` is manual. 6: reads commit statuses and check runs; external CI posts statuses.
- homu: sample config has `timeout = 21600` (6 h); the rest n/d.

## Kodiak
Source: [config reference](https://kodiakhq.com/docs/config-reference)
1/2/5/6: n/d; Kodiak only merges PRs passing GitHub branch protection, so it inherits GitHub's behaviour. 3: `merge.block_on_neutral_required_check_runs` (default false) can refuse `neutral`; `merge.dont_wait_on_status_checks` skips named checks. 4: with "up to date" required, Kodiak updates the branch right before merge so CI runs again.

## Graphite merge queue
Sources: [set-up](https://graphite.com/docs/set-up-merge-queue), [optimizations](https://graphite.com/docs/merge-queue-optimizations)
2: configurable timeout caps time at the head of the queue. 4: rebases onto latest trunk and reruns CI. 5: warns flaky tests cause evictions; no auto-rerun documented. 1/3/6: n/d.

## Aviator MergeQueue
Sources: [required checks](https://docs.aviator.co/mergequeue/how-to-guides/customize-required-checks), [pending runs](https://docs.aviator.co/mergequeue/concepts/pending-workflow-runs), [flaky](https://docs.aviator.co/mergequeue/concepts/flaky-test-management)
1. Per-check `acceptable_statuses`: default `success`; may add `skipped` or `missing` (never reported). `pending` ≠ `missing`. Wildcards need ≥1 match.
2. `wait_for_pending_github_workflows` (parallel mode, off by default) holds the PR until runs start; gives up after 1 h and lets it through. No CI-result timeout documented.
3. Only what `acceptable_statuses` lists passes; other conclusions n/d.
4. Draft PR with latest target branch, so fresh CI.
5. Beta, opt-in `retriable_checks`: reruns a failure judged flaky and keeps the PR queued.
6. "Any CI that integrates with GitHub status checks."

## Trunk merge queue
Sources: [CI checks](https://docs.trunk.io/merge-queue/getting-started/configure-ci-status-checks), [settings](https://docs.trunk.io/merge-queue/administration/advanced-settings), [re-run](https://docs.trunk.io/merge-queue/using-the-queue/rerun-failed-checks), [failures](https://docs.trunk.io/merge-queue/using-the-queue/handle-failed-pull-requests)
1. Admission waits for GitHub mergeability; no required statuses gives `START_TEST_RUN_NO_REQUIRED_STATUSES`.
2. "Timeout for tests to complete" (default 5 h) cancels the test; reason `TEST_RUN_TIMEOUT`.
3. n/d (only `TEST_RUN_REQUIRED_STATUS_FAILED`).
4. Tests on a queue branch (draft PR or `trunk-merge/**` push), so new CI runs.
5. Re-run failed GitHub Actions/Buildkite jobs: off by default; automatic for jobs you name; 2 re-runs per test start; only while "Pending Failure".
6. A required commit status posted by a separate workflow, with no timeout set, can leave the PR testing indefinitely.

## GitLab "Pipelines must succeed"
Sources: [auto-merge](https://docs.gitlab.com/user/project/merge_requests/auto_merge/), [merge trains](https://docs.gitlab.com/ci/pipelines/merge_trains/)
1. No pipeline = no successful pipeline, MR cannot merge.
2. n/d.
3. Skipped pipelines block unless "Skipped pipelines are considered successful"; other conclusions n/d.
4. New commits cancel auto-merge; so do new target commits unless automatic rebase is on.
5. Author retries jobs manually; a successful retry then merges.
6. External CI pipelines count; external status checks are a separate merge check.

## Patterns
1. **Missing:** nearly all block/wait; only Aviator (`missing`) can opt in to pass; GitLab blocks on no pipeline.
2. **Never starts:** PR-level protection, Kodiak, GitLab: no timeout documented; queues time out and dequeue (Aviator: 1 h, then admits).
3. **Conclusions:** success/skipped/neutral pass on GitHub; Mergify, Kodiak, Aviator, GitLab let you tighten/loosen; cancelled/timed_out/action_required read as failure; stale rarely documented.
4. **New head:** old results not reused; queues test a temp merge commit with fresh CI.
5. **Flake:** only Trunk, Aviator (beta), Mergify (default off) rerun automatically; others need manual retry.
6. **Statuses:** GitHub-based tools accept both; external CI satisfies a check by posting a status with the same context name.
