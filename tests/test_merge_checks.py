"""sf#878 (rebuilds sf#805's PR #817): the merge gate reads the repo's required check on the PR head before it merges (carehub PR #1199
merged on 7 Dec 2026 with every check queued). The rule, from docs/merge-gate-required-check-design.md: green merges; running or briefly
queued waits; a check whose jobs ran and failed goes back to build; a check that cannot go green because nothing runs it (queued 30
minutes, or its jobs cancelled without running) is CI down. The rollups are `gh pr view --json statusCheckRollup` as GitHub returns it;
carehub-1241.json and carehub-1192.json are the real rollups of 8 Dec 2026 (jobs CANCELLED after a day queued, required FAILURE)."""

import copy
import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import merge  # noqa: E402

NAME = 'CareHub required checks'
NEVER = '0001-01-01T00:00:00Z'      # GitHub's completedAt (and startedAt) of a run that has not happened
FIXTURES = ROOT / 'tests' / 'fixtures' / 'required-check'


def at(text):
    return datetime.fromisoformat(text.replace('Z', '+00:00')).timestamp()


def run(name, status, conclusion='', started='2026-12-07T03:17:29Z', job=1, **extra):
    return {'__typename': 'CheckRun', 'name': name, 'status': status, 'conclusion': conclusion, 'startedAt': started,
            'completedAt': NEVER if status != 'COMPLETED' else started, 'workflowName': 'PR checks',
            'detailsUrl': f'https://github.com/Braise-Lab/carehub/actions/runs/4775/job/{job}', **extra}


def real(n):
    return json.loads((FIXTURES / f'carehub-{n}.json').read_text())['statusCheckRollup']


# carehub PR #1199 at its merge, 2026-12-07T03:38:55Z: the three checks queued, "CareHub required checks" not created yet
PR_1199 = [run('Typecheck and changed tests', 'QUEUED'), run('Lint ratchet', 'QUEUED'), run('Browser journey', 'QUEUED')]


class RequiredCheck(unittest.TestCase):
    def verdict(self, rollup, now='2026-12-07T03:38:55Z', seen=None):
        return merge.required_check(rollup, NAME, at(now), seen)[0]

    def test_pr_1199_at_its_merge_waits(self):
        self.assertEqual(self.verdict(PR_1199), 'wait')

    def test_a_green_required_check_merges(self):
        self.assertEqual(self.verdict([run(NAME, 'COMPLETED', 'SUCCESS')]), 'green')

    def test_green_other_checks_without_the_required_one_never_merge(self):
        others = [run('Lint ratchet', 'COMPLETED', 'SUCCESS'), run('Browser journey', 'COMPLETED', 'SUCCESS')]
        self.assertEqual(self.verdict(others), 'wait')

    def test_a_required_check_that_ran_and_failed_goes_back(self):
        for conclusion in ('FAILURE', 'TIMED_OUT', 'STARTUP_FAILURE', 'ACTION_REQUIRED', 'SKIPPED'):
            with self.subTest(conclusion=conclusion):
                verdict, why = merge.required_check([run(NAME, 'COMPLETED', conclusion, steps=3)], NAME, at('2026-12-07T03:38:55Z'), None)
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
        rerun = [run(NAME, 'COMPLETED', 'FAILURE', started='2026-12-07T02:00:00Z', steps=3),
                 run(NAME, 'COMPLETED', 'SUCCESS', started='2026-12-07T03:00:00Z', job=2)]
        self.assertEqual(self.verdict(rerun), 'green')
        self.assertEqual(self.verdict(list(reversed(rerun))), 'green')

    def test_a_commit_status_of_that_name_counts_too(self):
        def status(state):
            return [{'__typename': 'StatusContext', 'context': NAME, 'state': state, 'startedAt': '2026-12-07T03:30:00Z'}]
        self.assertEqual(self.verdict(status('SUCCESS')), 'green')
        self.assertEqual(self.verdict(status('FAILURE')), 'failed')
        self.assertEqual(self.verdict(status('PENDING')), 'wait')


class JobsThatNeverRan(unittest.TestCase):
    """Owner, 8 Dec 2026 (sf#878 Q1 A): jobs cancelled or timed out without a step run are CI down, not a failed check; only a job that
    ran and failed goes back to build. `steps` is the number of steps GitHub's jobs API shows (bin/dispatch adds it for such jobs)."""

    def test_carehub_1241_jobs_cancelled_after_a_day_queued_is_ci_down_not_failed(self):
        for n in ('1241', '1192'):
            with self.subTest(pr=n):
                verdict, why = merge.required_check(real(n), NAME, at('2026-12-08T07:15:00Z'), None)
                self.assertEqual(verdict, 'down', why)
                self.assertIn('Typecheck and changed tests', why)

    def test_the_same_with_the_jobs_api_saying_no_step_ran(self):
        rollup = real('1241')
        for c in rollup:
            c['steps'] = 0 if c['name'] != NAME else 3
        self.assertEqual(merge.required_check(rollup, NAME, at('2026-12-08T07:15:00Z'), None)[0], 'down')

    def test_a_job_that_ran_and_failed_with_the_required_check_failed_is_failed(self):
        rollup = real('1241')
        lint = next(c for c in rollup if c['name'] == 'Lint ratchet')
        lint.update(conclusion='FAILURE', steps=6)
        verdict, why = merge.required_check(rollup, NAME, at('2026-12-08T07:15:00Z'), None)
        self.assertEqual(verdict, 'failed')
        self.assertIn('Lint ratchet', why)

    def test_a_job_that_hit_its_time_limit_after_a_step_ran_is_failed(self):
        rollup = real('1241')
        journey = next(c for c in rollup if c['name'] == 'Browser journey')
        journey.update(conclusion='TIMED_OUT', steps=4)
        self.assertEqual(merge.required_check(rollup, NAME, at('2026-12-08T07:15:00Z'), None)[0], 'failed')

    def test_a_newer_success_status_from_the_ci_fallback_over_a_failed_run_is_green(self):
        # sf#787's seam (owner, 8 Dec 2026, Q3 A): the fallback posts a commit status named after the required check on the head
        rollup = real('1241') + [{'__typename': 'StatusContext', 'context': NAME, 'state': 'SUCCESS', 'startedAt': '2026-12-08T06:00:00Z',
                                  'targetUrl': 'https://example.test/log'}]
        self.assertEqual(merge.required_check(rollup, NAME, at('2026-12-08T07:15:00Z'), None)[0], 'green')

    def test_an_older_fallback_status_under_a_newer_failed_run_is_not_green(self):
        rollup = copy.deepcopy(real('1241'))
        lint = next(c for c in rollup if c['name'] == 'Lint ratchet')
        lint.update(conclusion='FAILURE', steps=6)
        rollup.append({'__typename': 'StatusContext', 'context': NAME, 'state': 'SUCCESS', 'startedAt': '2026-12-08T01:00:00Z'})
        self.assertEqual(merge.required_check(rollup, NAME, at('2026-12-08T07:15:00Z'), None)[0], 'failed')

    def test_ci_down_since_is_thirty_minutes_after_the_jobs_were_queued(self):
        # the 4-hour ask (owner, 8 Dec 2026, Q5 B) counts from here: #1241's jobs were queued on 7 Dec at 04:59:30
        self.assertEqual(merge.down_since(real('1241'), NAME, None), at('2026-12-07T05:29:30Z'))
        self.assertEqual(merge.down_since(PR_1199, NAME, None), at('2026-12-07T03:47:29Z'))
        self.assertIsNone(merge.down_since([run(NAME, 'COMPLETED', 'SUCCESS')], NAME, None))


if __name__ == '__main__':
    unittest.main()
