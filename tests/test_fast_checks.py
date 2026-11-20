"""pane/steps/fast-checks (sf#336) runs a repo's own deterministic checks before a push: the ship.json steps marked static,
else package.json's lint and typecheck; one line on a pass, the failing check's tail on a failure."""

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

STEP = Path(__file__).resolve().parent.parent / 'pane' / 'steps' / 'fast-checks'


class FastChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)

    def run_checks(self):
        return subprocess.run([str(STEP), '--repo', str(self.repo)], capture_output=True, text=True, check=False)

    def test_static_ship_steps_run_and_a_pass_is_one_line(self):
        steps = [{'name': 'lint', 'run': 'echo lots of output; echo "$SHIP_BASE" > base.txt', 'static': True},
                 {'name': 'full gate', 'run': 'exit 9'}]  # fmt: skip
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps}))
        done = self.run_checks()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertRegex(done.stdout.strip(), r'^fast checks: 1 passed in \d+s \(slowest: lint \d+s\)$')
        self.assertEqual((self.repo / 'base.txt').read_text().strip(), 'origin/main')

    def test_a_failure_names_the_check_and_shows_only_its_tail(self):
        steps = [{'name': 'ok', 'run': 'true', 'static': True},
                 {'name': 'ESLint', 'run': 'for i in $(seq 1 100); do echo line $i; done; exit 3', 'static': True},
                 {'name': 'never reached', 'run': 'touch reached', 'static': True}]  # fmt: skip
        (self.repo / 'ship.json').write_text(json.dumps({'steps': steps}))
        done = self.run_checks()
        self.assertEqual(done.returncode, 1)
        self.assertIn('FAILED "ESLint" (exit 3)', done.stdout)
        self.assertIn('line 100', done.stdout)
        self.assertNotIn('line 60\n', done.stdout)
        self.assertFalse((self.repo / 'reached').exists())

    def test_without_ship_json_the_package_lint_and_typecheck_run(self):
        (self.repo / 'package.json').write_text(json.dumps({'scripts': {'lint': 'exit 0', 'build': 'exit 1'}}))
        self.assertEqual(json.loads((self.repo / 'package.json').read_text())['scripts']['lint'], 'exit 0')
        done = self.run_checks()
        self.assertEqual(done.returncode, 0, done.stdout)
        self.assertIn('1 passed', done.stdout)

    def test_nothing_declared_passes(self):
        done = self.run_checks()
        self.assertEqual(done.returncode, 0)
        self.assertIn('none declared', done.stdout)


if __name__ == '__main__':
    unittest.main()
