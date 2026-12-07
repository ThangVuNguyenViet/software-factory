"""sf#805: the merge gate reads the repo's required check on the PR head before it merges (carehub PR #1199 merged on 7 Dec 2026 with
every check queued). The rule, from the issue: green merges; running or briefly queued waits; failed goes back to build; queued 30 or
more minutes with no runner is CI down. The rollups below are `gh pr view --json statusCheckRollup` as GitHub returns it."""

import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from dispatcher import merge  # noqa: E402

NAME = 'CareHub required checks'
NEVER = '0001-01-01T00:00:00Z'      # GitHub's completedAt (and startedAt) of a run that has not happened


def at(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def run(name, status, conclusion='', started='2026-12-07T03:17:29Z'):
    return {'__typename': 'CheckRun', 'name': name, 'status': status, 'conclusion': conclusion, 'startedAt': started,
            'completedAt': NEVER if status != 'COMPLETED' else started, 'workflowName': 'PR checks'}


# carehub PR #1199 at its merge, 2026-12-07T03:38:55Z: the three checks queued, "CareHub required checks" not created yet
PR_1199 = [run('Typecheck and changed tests', 'QUEUED'), run('Lint ratchet', 'QUEUED'), run('Browser journey', 'QUEUED')]


class RequiredCheck(unittest.TestCase):
    def verdict(self, rollup, now='2026-12-07T03:38:55Z', seen=None):
        return merge.required_check(rollup, NAME, at(now), seen)[0]

    def test_pr_1199_at_its_merge_waits(self):
        self.assertEqual(self.verdict(PR_1199), 'wait')

    def test_a_green_required_check_merges(self):
        self.assertEqual(self.verdict(PR_1199[:0] + [run(NAME, 'COMPLETED', 'SUCCESS')]), 'green')

    def test_green_other_checks_without_the_required_one_never_merge(self):
        others = [run('Lint ratchet', 'COMPLETED', 'SUCCESS'), run('Browser journey', 'COMPLETED', 'SUCCESS')]
        self.assertEqual(self.verdict(others), 'wait')

    def test_a_failed_or_cancelled_required_check_goes_back(self):
        for conclusion in ('FAILURE', 'CANCELLED', 'TIMED_OUT', 'STARTUP_FAILURE', 'ACTION_REQUIRED', 'SKIPPED'):
            with self.subTest(conclusion=conclusion):
                verdict, why = merge.required_check([run(NAME, 'COMPLETED', conclusion)], NAME, at('2026-12-07T03:38:55Z'), None)
                self.assertEqual(verdict, 'failed')
                self.assertIn(conclusion.lower(), why)

    def test_a_running_required_check_waits_however_long(self):
        self.assertEqual(self.verdict([run(NAME, 'IN_PROGRESS', started='2026-12-07T01:00:00Z')]), 'wait')

    def test_a_queue_is_ci_down_at_thirty_minutes(self):
        queued = [run(NAME, 'QUEUED', started='2026-12-07T03:00:00Z')]
        self.assertEqual(self.verdict(queued, now='2026-12-07T03:29:59Z'), 'wait')
        self.assertEqual(self.verdict(queued, now='2026-12-07T03:30:00Z'), 'down')

    def test_pr_1199_queued_half_an_hour_is_ci_down(self):
        verdict, why = merge.required_check(PR_1199, NAME, at('2026-12-07T03:47:29Z'), None)
        self.assertEqual(verdict, 'down')
        self.assertIn('30 minutes', why)

    def test_other_checks_running_while_the_required_one_is_not_created_waits(self):
        rollup = [run('Typecheck and changed tests', 'IN_PROGRESS', started='2026-12-07T01:00:00Z'),
                  run('Lint ratchet', 'COMPLETED', 'SUCCESS', started='2026-12-07T01:00:00Z')]
        self.assertEqual(self.verdict(rollup), 'wait')

    def test_no_checks_at_all_is_down_thirty_minutes_after_the_dispatcher_first_saw_the_head(self):
        self.assertEqual(self.verdict([], now='2026-12-07T03:38:55Z', seen=at('2026-12-07T03:20:00Z')), 'wait')
        self.assertEqual(self.verdict([], now='2026-12-07T03:50:00Z', seen=at('2026-12-07T03:20:00Z')), 'down')
        self.assertEqual(self.verdict([]), 'wait')

    def test_a_queued_run_github_gives_no_start_time_counts_from_when_the_dispatcher_saw_it(self):
        queued = [run(NAME, 'QUEUED', started=NEVER)]
        self.assertEqual(self.verdict(queued, now='2026-12-07T03:38:55Z', seen=at('2026-12-07T03:30:00Z')), 'wait')
        self.assertEqual(self.verdict(queued, now='2026-12-07T04:10:00Z', seen=at('2026-12-07T03:30:00Z')), 'down')

    def test_the_newest_run_of_the_required_check_counts(self):
        rerun = [run(NAME, 'COMPLETED', 'FAILURE', started='2026-12-07T02:00:00Z'),
                 run(NAME, 'COMPLETED', 'SUCCESS', started='2026-12-07T03:00:00Z')]
        self.assertEqual(self.verdict(rerun), 'green')
        self.assertEqual(self.verdict(list(reversed(rerun))), 'green')

    def test_a_commit_status_of_that_name_counts_too(self):
        def status(state):
            return [{'__typename': 'StatusContext', 'context': NAME, 'state': state, 'startedAt': '2026-12-07T03:30:00Z'}]
        self.assertEqual(self.verdict(status('SUCCESS')), 'green')
        self.assertEqual(self.verdict(status('FAILURE')), 'failed')
        self.assertEqual(self.verdict(status('PENDING')), 'wait')


if __name__ == '__main__':
    unittest.main()
