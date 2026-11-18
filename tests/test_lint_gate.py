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

    def test_a_new_python_script_in_bin_is_checked_without_editing_ruff_toml(self):
        # Every PR that added a script used to append it to ruff.toml's include list, and two such PRs always conflicted (#50, #54).
        self.plant('bin/lint-probe-new-tool', '#!/usr/bin/env python3\nimport os\n')
        result = run('ruff check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('bin/lint-probe-new-tool', result.stdout + result.stderr)

    def test_shell_scripts_and_plists_in_bin_are_not_parsed_as_python(self):
        listed = subprocess.run(
            ['uvx', 'ruff@0.17.4', 'check', '--show-files', '.'], cwd=ROOT, capture_output=True, text=True, check=False
        ).stdout
        for name in ('libexec/check-explainer', 'libexec/gh-agent', 'libexec/review-page', 'launchd/dev.dartdesk.worktree-sweep.plist'):
            self.assertNotIn(f'/{name}\n', listed, name)
        self.assertIn('/bin/ship\n', listed)

    def test_ruff_format_fails_on_unformatted_code(self):
        self.plant('tests/lint_probe_format.py', 'x  =  {  "a":1 }\n')
        self.assertNotEqual(run('ruff format').returncode, 0)

    def test_procedures_step_fails_on_a_failing_test(self):
        self.plant(
            'procedures/lint-probe.test.mjs', "import test from 'node:test';\ntest('fails', () => { throw new Error('planted'); });\n"
        )
        self.assertNotEqual(run('procedures').returncode, 0)

    def test_review_page_step_fails_on_a_page_with_its_own_colours(self):
        # A hand-written page with light colours was unreadable in AO's dark mode (pi-steer-review.html, 2026-11-12).
        self.assertTrue(step('review pages follow the theme')['static'])
        self.assertEqual(run('review pages follow the theme').returncode, 0)
        self.plant('lint-probe-review.html', (ROOT / 'review' / 'fixtures' / 'light-only.html').read_text())
        result = run('review pages follow the theme')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('lint-probe-review.html:5: a <style> block writes a colour down (#1d1d1f)', result.stderr)

    def test_mermaid_step_fails_on_the_two_diagrams_that_shipped_broken(self):
        # PR 76's description did not parse ("Parse error on line 12 ... output / wait / kill"); a ';' in a state label drew stray states.
        self.assertTrue(step('Mermaid diagrams parse')['static'])
        self.assertEqual(run('Mermaid diagrams parse').returncode, 0)
        fixtures = ROOT / 'review' / 'fixtures'
        self.plant('lint-probe-pr-description.md', (fixtures / 'pr-76-description.md').read_text())
        self.plant('lint-probe-semicolon.html', (fixtures / 'semicolon-label.html').read_text())
        result = run('Mermaid diagrams parse')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('lint-probe-pr-description.md:6: Mermaid cannot parse it: Parse error on line 12', result.stderr)
        self.assertIn("lint-probe-semicolon.html:3: a ';' in a label", result.stderr)


if __name__ == '__main__':
    unittest.main()
