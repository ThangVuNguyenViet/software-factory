"""Four commands in bin/ (sf#184 for ship, sf#185 for sdlc, loop and harness; sf#349 retired machine): `bin/<entry> <verb>` runs each step from
libexec/, and each old bin/ name still runs it for one release after one line on stderr naming its new form."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHIP = ROOT / 'bin' / 'ship'
sys.path.insert(0, str(ROOT / 'libexec'))
import ship_steps
import steps


def run(*argv):
    return subprocess.run([sys.executable, *map(str, argv)], cwd=ROOT, capture_output=True, text=True, check=False)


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
                alias = ROOT / 'bin' / script
                if script not in steps.KEPT_OLD_NAMES:
                    self.assertFalse(alias.exists(), f'{script} has no old name in bin/ (sf#355)')
                    continue
                self.assertTrue(os.access(alias, os.X_OK), alias)
                self.assertIn(f"ship_steps.alias('{script}', sys.argv[1:])", alias.read_text())

    def test_the_alias_says_its_new_form_once_and_passes_arguments_and_exit_code(self):
        new = run(SHIP, 'ratchet', '--help')
        old = run(ROOT / 'bin' / 'ratchet', '--help')
        self.assertEqual((old.returncode, old.stdout), (new.returncode, new.stdout))
        said = old.stderr.splitlines()
        self.assertEqual(said[0], 'ratchet: renamed to `ship ratchet` (sf#184); `bin/ratchet` goes after one release.')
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
    def test_bin_holds_the_four_commands_and_the_old_names_only(self):
        # Single-purpose commands added after sf#185; each is its own entry point on purpose.
        standalone = {'cost-ledger', 'critic-decide', 'dispatch', 'heavy', 'sf-install', 'worktree-tidy'}
        old = set(steps.OLD_NAMES) | {'ship-local'} | standalone
        # Python's bytecode cache is no entry point: a gate run without PYTHONDONTWRITEBYTECODE writes it when a test loads bin/ship.
        self.assertEqual({p.name for p in (ROOT / 'bin').iterdir()} - old - {'__pycache__'}, set(steps.ENTRIES))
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
        new = run(ROOT / 'bin' / 'sdlc', 'sync', '--help')
        old = run(ROOT / 'bin' / 'sdlc-sync', '--help')
        self.assertEqual((old.returncode, old.stdout), (new.returncode, new.stdout))
        self.assertEqual(old.stderr.splitlines()[0], 'sdlc-sync: renamed to `sdlc sync` (sf#185); `bin/sdlc-sync` goes after one release.')

    def test_an_unknown_step_fails_and_names_the_help(self):
        done = run(ROOT / 'bin' / 'harness', 'nope')
        self.assertEqual(done.returncode, 1)
        self.assertIn('`harness --help`', done.stderr)


if __name__ == '__main__':
    unittest.main()
