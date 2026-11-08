"""ship.json's static steps catch what they are for: a new ruff finding, unformatted Python and a failing procedure test.

Each test plants a mistake in this checkout, runs the step's own command from ship.json, and removes the mistake.
"""

import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def step(name):
    steps = {s['name']: s for s in json.loads((ROOT / 'ship.json').read_text())['steps']}
    return steps[name]


def run(name):
    return subprocess.run(step(name)['run'], shell=True, cwd=ROOT, capture_output=True, text=True, check=False)


class Planted(unittest.TestCase):
    def plant(self, path, text):
        target = ROOT / path
        target.write_text(text)
        self.addCleanup(target.unlink)

    def test_steps_are_static(self):
        for name in ('ruff check', 'ruff format', 'procedures'):
            self.assertTrue(step(name)['static'], name)

    def test_ruff_check_passes_on_the_committed_tree(self):
        result = run('ruff check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_ruff_check_fails_on_a_new_finding(self):
        self.plant('tests/lint_probe_unused.py', 'import os\n')
        result = run('ruff check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('F401', result.stdout)

    def test_ruff_format_fails_on_unformatted_code(self):
        self.plant('tests/lint_probe_format.py', 'x  =  {  "a":1 }\n')
        self.assertNotEqual(run('ruff format').returncode, 0)

    def test_procedures_step_fails_on_a_failing_test(self):
        self.plant(
            'procedures/lint-probe.test.mjs', "import test from 'node:test';\ntest('fails', () => { throw new Error('planted'); });\n"
        )
        self.assertNotEqual(run('procedures').returncode, 0)


if __name__ == '__main__':
    unittest.main()
