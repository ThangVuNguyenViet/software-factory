"""One ship command (sf#184): `bin/ship <verb>` runs each ship step from libexec/, and each old bin/ name still runs it for one
release after one line on stderr naming its new form."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
sys.path.insert(0, str(ROOT / 'libexec'))
import ship_steps

# A ship run's files go to a folder of the test's own, never the Mac's ~/.dsh/state/ship-runs (bin/shiprun.py).
RUNS = tempfile.TemporaryDirectory()


def run(*argv):
    env = {**os.environ, 'SHIP_RUNS_DIR': RUNS.name}
    return subprocess.run([sys.executable, *map(str, argv)], cwd=ROOT, env=env, capture_output=True, text=True, check=False)


class ShipVerbs(unittest.TestCase):
    def test_help_fits_one_screen_and_names_the_owners_command(self):
        done = run(SHIP, '--help')
        self.assertEqual(done.returncode, 0)
        self.assertLessEqual(len(done.stdout.splitlines()), 30)
        self.assertIn('ship merge <pr> --commit SHA', done.stdout)
        self.assertIn('ship status', done.stdout)
        for verb in ship_steps.STEPS:
            self.assertIn(verb, done.stdout)

    def test_every_step_lives_in_libexec_and_its_old_name_is_an_alias(self):
        for verb, script in ship_steps.STEPS.items():
            with self.subTest(verb):
                self.assertTrue(os.access(ROOT / 'libexec' / script, os.X_OK), script)
                if verb in ship_steps.NEW_STEPS:
                    self.assertFalse((ROOT / 'bin' / script).exists(), f'{script} is new, so it has no old name in bin/')
                    continue
                alias = ROOT / 'bin' / script
                self.assertTrue(os.access(alias, os.X_OK), alias)
                self.assertIn(f"ship_steps.alias('{script}', sys.argv[1:])", alias.read_text())

    def test_the_alias_says_its_new_form_once_and_passes_arguments_and_exit_code(self):
        new = run(SHIP, 'ci-state', 'only-one-arg')
        old = run(ROOT / 'bin' / 'ci-state', 'only-one-arg')
        self.assertEqual(new.returncode, 2)
        self.assertEqual((old.returncode, old.stdout), (new.returncode, new.stdout))
        said = old.stderr.splitlines()
        self.assertEqual(said[0], 'ci-state: renamed to `ship ci-state` (sf#184); `bin/ci-state` goes after one release.')
        self.assertEqual(said[1:], new.stderr.splitlines())
        self.assertNotIn('renamed', new.stderr)

    def test_ship_merge_runs_the_terminal_ship_command_and_the_old_ao_path_keeps_its_flags(self):
        done = run(SHIP, 'merge', '--help')
        self.assertIn('usage: ship-merge', done.stdout)
        self.assertIn('--commit', done.stdout)
        old = run(SHIP, 'merge', '--report', 'nowhere', '--pr', '7')
        self.assertIn('ship: `ship merge` is deprecated', old.stderr)

    def test_a_pr_number_is_the_default_path(self):
        done = run(SHIP, '7')
        self.assertEqual(done.returncode, 2)
        self.assertTrue(done.stderr.startswith('usage: ship '), done.stderr)
        self.assertIn('--page', done.stderr)


if __name__ == '__main__':
    unittest.main()
