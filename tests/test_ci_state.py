"""loop/scripts/ci_state.py and bin/ship ci-state: a hosted check that never ran is NOT RUN, never failed and never a blocker.

The billing case is the real one from software-factory PR 121 on 2026-11-12: `static / static` completed with conclusion failure, zero
steps, no runner, and the annotation "The job was not started because recent account payments have failed or your spending limit
needs to be increased".
"""

import importlib.machinery
import importlib.util
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))
import ci_state

BILLING = (
    'The job was not started because recent account payments have failed or your spending limit needs to be increased. '
    "Please check the 'Billing & plans' section in your settings"
)
REFUSED = {
    'id': 131123645513,
    'name': 'static / static',
    'status': 'completed',
    'conclusion': 'failure',
    'app': {'slug': 'github-actions'},
    'output': {'title': None, 'summary': '', 'annotations_count': 2},
}


def load_cli():
    loader = importlib.machinery.SourceFileLoader('ci_state_cli', str(ROOT / 'libexec' / 'ci-state'))
    spec = importlib.util.spec_from_loader('ci_state_cli', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


class CheckState(unittest.TestCase):
    def test_a_billing_refused_job_is_not_run(self):
        self.assertTrue(ci_state.needs_evidence(REFUSED))
        annotations = [{'message': BILLING}, {'message': 'The ubuntu-latest label will migrate'}]
        self.assertEqual(ci_state.check_state(REFUSED, annotations), (ci_state.NOT_RUN, 'billing'))

    def test_a_job_with_zero_steps_and_no_runner_is_not_run(self):
        self.assertEqual(ci_state.check_state(REFUSED, [], job={'steps': [], 'runner_name': ''}), (ci_state.NOT_RUN, 'zero steps'))

    def test_startup_failure_and_cancelled_are_not_run(self):
        for conclusion in ('startup_failure', 'cancelled', 'stale'):
            self.assertEqual(ci_state.check_state({'status': 'completed', 'conclusion': conclusion})[0], ci_state.NOT_RUN)

    def test_a_check_that_ran_and_failed_is_failed(self):
        ran = {**REFUSED, 'output': {'annotations_count': 1}}
        self.assertEqual(ci_state.check_state(ran, [{'message': 'Process completed with exit code 1.'}]), (ci_state.FAILED, 'failure'))
        self.assertEqual(
            ci_state.check_state(ran, [], job={'steps': [{'name': 'ruff'}], 'runner_name': 'GitHub Actions 3'})[0], ci_state.FAILED
        )

    def test_passed_and_pending(self):
        self.assertEqual(ci_state.check_state({'status': 'completed', 'conclusion': 'success'})[0], ci_state.PASSED)
        self.assertEqual(ci_state.check_state({'status': 'queued'})[0], ci_state.PENDING)


class Summary(unittest.TestCase):
    def test_only_a_real_failure_fails(self):
        self.assertEqual(ci_state.summary([ci_state.NOT_RUN, ci_state.NOT_RUN]), 'NOT_RUN')
        self.assertEqual(ci_state.summary([ci_state.NOT_RUN, ci_state.PASSED]), 'SUCCESS')
        self.assertEqual(ci_state.summary([ci_state.NOT_RUN, ci_state.FAILED]), 'FAILURE')
        self.assertEqual(ci_state.summary([]), 'NONE')

    def test_the_page_label_says_ci_not_run(self):
        self.assertEqual(ci_state.page_label([ci_state.NOT_RUN]), 'CI not run')
        self.assertEqual(ci_state.page_label([]), 'CI not run')


class Cli(unittest.TestCase):
    def fake_get(self, calls):
        answers = {
            'repos/o/r/commits/abc/check-runs?per_page=100': {'check_runs': [REFUSED, {**REFUSED, 'id': 2, 'name': 'reviewed / reviewed'}]},
            f'repos/o/r/check-runs/{REFUSED["id"]}/annotations': [{'message': BILLING}],
            'repos/o/r/check-runs/2/annotations': [{'message': BILLING}],
            'repos/o/r/commits/abc/status': {'statuses': []},
        }

        def get(path):
            calls.append(path)
            return answers[path]

        return get

    def test_a_billing_blocked_commit_exits_0_with_ci_not_run(self):
        calls, out = [], io.StringIO()
        with redirect_stdout(out):
            code = load_cli().main(['o/r', 'abc', '--json'], get=self.fake_get(calls))
        self.assertEqual(code, 0)
        said = json.loads(out.getvalue())
        self.assertEqual((said['summary'], said['label']), ('NOT_RUN', 'CI not run'))
        self.assertTrue(all('/merge' not in path for path in calls))


if __name__ == '__main__':
    unittest.main()
