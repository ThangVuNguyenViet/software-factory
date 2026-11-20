"""Five commands in bin/ (sf#184 for ship, sf#185 for sdlc, loop, machine and harness): `bin/<entry> <verb>` runs each step from
libexec/, and each old bin/ name still runs it for one release after one line on stderr naming its new form."""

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
import steps

# A ship run's files go to a folder of the test's own, never the Mac's ~/.dsh/state/ship-runs (libexec/shiprun.py).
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


class EntryPoints(unittest.TestCase):
    def test_bin_holds_the_five_commands_and_the_old_names_only(self):
        old = set(steps.OLD_NAMES) | {'ship-local'}
        # Python's bytecode cache is git-ignored: a test that loads bin/ship as a module writes it under a worker with no
        # PYTHONDONTWRITEBYTECODE (sf#310).
        listed = {p.name for p in (ROOT / 'bin').iterdir()} - {'__pycache__'}
        self.assertEqual(listed - old, set(steps.ENTRIES))
        self.assertFalse(list((ROOT / 'bin').glob('*.plist')))

    def test_each_help_fits_one_screen_and_names_every_step(self):
        for entry, verbs in steps.ENTRIES.items():
            with self.subTest(entry):
                done = subprocess.run(
                    ['/usr/bin/python3', str(ROOT / 'bin' / entry), '--help'], capture_output=True, text=True, check=False
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertLessEqual(len(done.stdout.splitlines()), 30)
                for verb in verbs:
                    self.assertIn(f' {verb}', done.stdout)

    def test_every_old_name_is_an_alias_of_a_libexec_step(self):
        for old, (entry, _verb) in steps.OLD_NAMES.items():
            with self.subTest(old):
                self.assertTrue(os.access(ROOT / 'libexec' / old, os.X_OK), old)
                self.assertTrue(os.access(ROOT / 'bin' / old, os.X_OK), old)
                if entry != 'ship':
                    self.assertIn(f"steps.alias('{old}', sys.argv[1:])", (ROOT / 'bin' / old).read_text())

    def test_an_alias_says_its_new_form_once_and_keeps_output_and_exit_code(self):
        new = run(ROOT / 'bin' / 'sdlc', 'rule-table', '--check', 'AGENTS.md')
        old = run(ROOT / 'bin' / 'rule-table', '--check', 'AGENTS.md')
        self.assertEqual(new.returncode, 0, new.stderr)
        self.assertEqual((old.returncode, old.stdout), (new.returncode, new.stdout))
        self.assertEqual(old.stderr, 'rule-table: renamed to `sdlc rule-table` (sf#185); `bin/rule-table` goes after one release.\n')

    def test_an_unknown_step_fails_and_names_the_help(self):
        done = run(ROOT / 'bin' / 'machine', 'nope')
        self.assertEqual(done.returncode, 1)
        self.assertIn('`machine --help`', done.stderr)


if __name__ == '__main__':
    unittest.main()
