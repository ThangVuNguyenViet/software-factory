"""CI is not a blocker (owner, 9 Dec 2026, ADR 0046): libexec/ci_checks.py gives one answer for a PR head's checks.
Green CI is used, a failing conclusion blocks, and CI that did not answer (none, stuck, queued too long, cancelled) is answered by the
repo's own checks run on the exact head, recorded on the PR and kept per head."""

import json
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import ci_checks as ci  # noqa: E402

NOW = 1_800_000_000.0
LONG_AGO = '2026-11-14T10:00:00Z'  # the carehub runs that sat queued since 14 Nov
JUST_NOW = '2026-12-09T09:58:00Z'


def iso(epoch):
    import time

    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(epoch))


def run(conclusion, name='test'):
    return {'name': name, 'status': 'COMPLETED', 'conclusion': conclusion}


def queued(started, name='test'):
    return {'name': name, 'status': 'QUEUED', 'conclusion': '', 'startedAt': started}


def local(state):
    return {'context': ci.LOCAL_CONTEXT, 'state': state}


class Decide(unittest.TestCase):
    def state(self, rollup, now=None):
        return ci.decide(rollup, now or ci.time.time()).state

    def test_green_ci_is_used(self):
        self.assertEqual(self.state([run('SUCCESS'), run('SKIPPED', 'lint'), run('NEUTRAL', 'x')]), 'green')

    def test_a_failing_conclusion_blocks_even_with_a_green_local_run(self):
        self.assertEqual(self.state([run('FAILURE'), local('SUCCESS')]), 'red')
        self.assertEqual(self.state([{'context': 'ci/x', 'state': 'ERROR'}]), 'red')

    def test_queued_since_14_nov_is_stuck_and_asks_for_a_local_run(self):
        self.assertEqual(self.state([queued(LONG_AGO)]), 'local')

    def test_young_queued_run_waits_without_a_local_run(self):
        self.assertEqual(self.state([queued(iso(NOW - 120))], NOW), 'wait')

    def test_cancelled_timed_out_and_no_runner_are_not_failures(self):
        for conclusion in ('CANCELLED', 'TIMED_OUT', 'STARTUP_FAILURE', 'ACTION_REQUIRED'):
            self.assertEqual(self.state([run(conclusion)]), 'local', conclusion)

    def test_no_checks_at_all_asks_for_a_local_run(self):
        self.assertEqual(self.state([]), 'local')

    def test_green_local_result_counts_as_the_check_beside_stuck_ci(self):
        self.assertEqual(self.state([queued(LONG_AGO), local('SUCCESS')]), 'green')

    def test_red_local_result_is_a_real_failure(self):
        self.assertEqual(self.state([queued(LONG_AGO), local('FAILURE')]), 'red')

    def test_local_run_in_flight_waits(self):
        self.assertEqual(self.state([queued(LONG_AGO), local('PENDING')], NOW), 'wait')

    def test_invariants_over_random_rollups(self):
        rng = random.Random(9)
        pool = [
            run('SUCCESS'),
            run('FAILURE'),
            run('CANCELLED'),
            queued(LONG_AGO),
            queued(iso(NOW - 60)),
            run('SKIPPED'),
            {'context': 'c', 'state': 'SUCCESS'},
            {'context': 'c', 'state': 'PENDING'},
        ]
        for _ in range(400):
            rollup = [rng.choice(pool) for _ in range(rng.randint(0, 5))]
            got = ci.decide(rollup, NOW).state
            self.assertEqual(got, ci.decide(list(reversed(rollup)), NOW).state, 'order must not matter')
            if any(r.get('conclusion') == 'FAILURE' for r in rollup):
                self.assertEqual(got, 'red')
                self.assertEqual(ci.decide(rollup + [local('SUCCESS')], NOW).state, 'red', 'a local green never hides a red CI')
            else:
                self.assertEqual(ci.decide(rollup + [local('SUCCESS')], NOW).state, 'green')
                self.assertEqual(ci.decide(rollup + [local('FAILURE')], NOW).state, 'red')
            if got == 'green':
                self.assertEqual(ci.decide(rollup + [local('SUCCESS')], NOW).state, 'green')


class Verdict(unittest.TestCase):
    def setUp(self):
        self.spawned = []

    def ask(self, rollup, sha='a' * 40):
        gh = lambda *args: json.dumps({'statusCheckRollup': rollup, 'headRefOid': sha})
        return ci.verdict('o/r', 7, gh=gh, now=NOW, spawn=lambda *a: self.spawned.append(a))

    def test_stuck_ci_starts_a_local_run_on_that_head_and_waits(self):
        got = self.ask([queued(LONG_AGO)])
        self.assertEqual((got.state, self.spawned), ('wait', [('o/r', 7, 'a' * 40)]))

    def test_green_ci_starts_nothing(self):
        self.assertTrue(self.ask([run('SUCCESS')]).green)
        self.assertEqual(self.spawned, [])

    def test_a_run_already_going_or_done_for_the_head_is_not_started_again(self):
        self.assertEqual(
            self.ask([queued(LONG_AGO), {'context': ci.LOCAL_CONTEXT, 'state': 'PENDING', 'startedAt': iso(NOW - 60)}]).state, 'wait'
        )
        self.assertTrue(self.ask([queued(LONG_AGO), local('SUCCESS')]).green)
        self.assertEqual(self.ask([queued(LONG_AGO), local('ERROR')]).state, 'wait')  # could not run here: said on the PR, not re-run
        self.assertEqual(self.spawned, [])

    def test_a_dead_run_starts_again_and_a_new_head_runs(self):
        old = {'context': ci.LOCAL_CONTEXT, 'state': 'PENDING', 'startedAt': iso(NOW - ci.LOCK_STALE - 60)}
        self.ask([queued(LONG_AGO), old])
        self.ask([queued(LONG_AGO)], sha='b' * 40)
        self.assertEqual([s[2] for s in self.spawned], ['a' * 40, 'b' * 40])

    def test_an_unreadable_pr_waits_and_starts_nothing(self):
        def boom(*a):
            raise RuntimeError('502')

        got = ci.verdict('o/r', 7, gh=boom, spawn=lambda *a: self.spawned.append(a))
        self.assertEqual((got.state, self.spawned), ('wait', []))


class RunLocal(unittest.TestCase):
    """The executor against a real git repo: the exact head is checked out, the result is cached and posted."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.origin, self.work = self.tmp / 'origin.git', self.tmp / 'work'
        git = lambda *a, cwd=self.work: subprocess.run(['git', *a], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()
        subprocess.run(['git', 'init', '-q', '--bare', str(self.origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.work)], check=True, capture_output=True)
        git('config', 'user.email', 't@t')
        git('config', 'user.name', 't')
        (self.work / 'marker').write_text('head one')
        git('add', '.')
        git('commit', '-qm', 'one')
        self.sha1 = git('rev-parse', 'HEAD')
        (self.work / 'marker').write_text('head two')
        git('commit', '-qam', 'two')
        self.sha2 = git('rev-parse', 'HEAD')
        git('push', '-q', 'origin', 'HEAD')
        self.calls = []

    def gh(self, *args):
        self.calls.append(args)
        return ''

    def go(self, sha, commands):
        entry = {'slug': 'o/r', 'path': str(self.work), 'local_checks': commands}
        return ci.run_local('o/r', 7, sha, gh=self.gh, merge_entry=entry)

    def test_green_run_checks_out_that_exact_head_and_posts_status_and_output(self):
        out = self.go(self.sha1, ['grep -q "head one" marker && echo checked-one'])  # fails if the checkout were head two
        self.assertEqual(out, 'success')
        status = next(c for c in self.calls if c[0] == 'api')  # the head's status is what the next read (and every machine) sees
        self.assertIn(f'repos/o/r/statuses/{self.sha1}', status)
        self.assertIn('state=success', status)
        self.assertIn(f'context={ci.LOCAL_CONTEXT}', status)
        comment = next(c for c in self.calls if c[:2] == ('pr', 'comment'))[-1]
        self.assertIn('checked-one', comment)
        self.assertIn('grep -q', comment)

    def test_red_run_is_a_failure_with_its_output_and_stops_at_the_first_red_command(self):
        out = self.go(self.sha2, ['echo typecheck-error-here; exit 2', 'echo never-runs'])
        self.assertEqual(out, 'failure')
        self.assertIn('state=failure', next(c for c in self.calls if c[0] == 'api'))
        comment = next(c for c in self.calls if c[:2] == ('pr', 'comment'))[-1]
        self.assertIn('typecheck-error-here', comment)
        self.assertNotIn('never-runs', comment)

    def test_a_missing_tool_is_not_a_red_result_on_the_change(self):
        self.assertEqual(self.go(self.sha2, ['no-such-tool-anywhere --x']), 'unrunnable')
        self.assertIn('state=error', next(c for c in self.calls if c[0] == 'api'))  # says so on the head; never red

    def test_repo_without_configured_checks_is_reported_not_guessed(self):
        self.assertEqual(self.go(self.sha2, []), 'unrunnable')

    def test_ship_json_steps_are_the_fallback_commands(self):
        tree = Path(self.tmp / 't')
        tree.mkdir()
        (tree / 'ship.json').write_text(json.dumps({'steps': [{'name': 'a', 'run': 'true'}, {'name': 'b', 'run': 'echo hi'}]}))
        self.assertEqual(ci.commands_for({'slug': 'o/r'}, tree), ['true', 'echo hi'])
        self.assertEqual(ci.commands_for({'slug': 'o/r', 'local_checks': ['x']}, tree), ['x'])


if __name__ == '__main__':
    unittest.main()
