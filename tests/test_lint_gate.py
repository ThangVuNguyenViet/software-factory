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
        for name in ('ruff check', 'ruff format'):
            self.assertTrue(step(name)['static'], name)

    def test_ruff_check_passes_on_the_committed_tree(self):
        result = run('ruff check')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_ruff_check_warns_on_a_new_finding(self):
        self.plant('tests/lint_probe_unused.py', 'import os\n')
        result = run('ruff check')
        self.assertNotEqual(result.returncode, 0)  # the step fails; the gate itself is advisory (owner, 2026-12-03)
        self.assertIn('F401', result.stdout)

    def test_a_new_python_script_in_bin_is_checked_without_editing_ruff_toml(self):
        # Every PR that added a script used to append it to ruff.toml's include list, and two such PRs always conflicted (#50, #54).
        self.plant('bin/lint-probe-new-tool', '#!/usr/bin/env python3\nimport os\n')
        result = run('ruff check')
        self.assertIn('bin/lint-probe-new-tool', result.stdout + result.stderr)

    def test_shell_scripts_and_plists_in_bin_are_not_parsed_as_python(self):
        listed = subprocess.run(
            ['uvx', 'ruff@0.17.4', 'check', '--show-files', '.'], cwd=ROOT, capture_output=True, text=True, check=False
        ).stdout
        for name in ('libexec/gh-agent', 'libexec/review-page'):
            self.assertNotIn(f'/{name}\n', listed, name)
        self.assertIn('/bin/ship\n', listed)

    def test_ruff_format_fails_on_unformatted_code(self):
        self.plant('tests/lint_probe_format.py', 'x  =  {  "a":1 }\n')
        self.assertNotEqual(run('ruff format').returncode, 0)

if __name__ == '__main__':
    unittest.main()
