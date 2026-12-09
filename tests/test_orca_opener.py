"""libexec/orca-opener (owner, 7 Dec 2026, sf#831): the Mac opens a page's session in Orca on whichever machine serves the page.
A fake `orca` stands for the Mac's CLI: brother-vm's terminal is found only with --environment brother-vm."""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OPENER = ROOT / 'libexec' / 'orca-opener'

FAKE = r'''#!/bin/sh
echo "$@" >> "$CALLS"
case "$1 $2" in
  "environment list") echo '{"ok":true,"result":{"environments":[{"name":"my-pc"},{"name":"brother-vm"}]}}'; exit 0;;
  "terminal switch")
    case "$*" in *"term_abcdef12"*"--environment brother-vm"*) echo "Requested focus for terminal term_abcdef12."; exit 0;; esac
    case "$*" in *"--environment"*) echo "terminal not found" >&2; exit 1;; esac
    echo "Focus request for terminal term_abcdef12 was superseded or host navigation was skipped (tab x)."; exit 0;;
  "worktree activate") exit 1;;
esac
'''


class Opener(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        fake = self.tmp / 'orca'
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.calls = self.tmp / 'calls'
        self.env = {**os.environ, 'ORCA_OPENER_ORCA': str(fake), 'CALLS': str(self.calls), 'ORCA_OPENER_STATE': str(self.tmp / 's.json'),
                    'ORCA_OPENER_NO_RAISE': '1'}

    def open(self, req):
        done = subprocess.run([str(OPENER), '--open', json.dumps(req)], capture_output=True, text=True, env=self.env, timeout=60)
        return json.loads(done.stdout)

    def test_a_page_served_on_brother_vm_opens_its_terminal_with_that_environment_and_remembers_it(self):
        got = self.open({'terminal': 'term_abcdef12', 'cwd': '/home/u/w', 'host': 'khampha'})
        self.assertEqual(got, {'ok': True, 'environment': 'brother-vm', 'opened': 'terminal'})
        self.assertEqual(json.loads((self.tmp / 's.json').read_text()), {'last': 'brother-vm'})
        first = self.calls.read_text().splitlines()
        self.calls.unlink()
        self.open({'terminal': 'term_abcdef12', 'host': 'khampha'})
        self.assertIn('--environment brother-vm', [c for c in self.calls.read_text().splitlines() if c.startswith('terminal')][0],
                      'the machine that worked last is tried first')
        self.assertTrue(any('my-pc' in c for c in first))

    def test_a_skipped_switch_is_never_reported_as_opened(self):
        self.env['ORCA_OPENER_ORCA'] = str(self.tmp / 'orca')
        got = self.open({'terminal': 'term_zzzzzz99', 'cwd': '/x', 'host': 'nowhere'})
        self.assertFalse(got['ok'])

    def test_only_a_terminal_handle_and_an_absolute_folder_are_accepted(self):
        self.assertFalse(self.open({'terminal': 'rm -rf /', 'host': 'x'})['ok'])
        self.assertFalse(self.open({'cwd': '../etc', 'host': 'x'})['ok'])
        self.assertFalse(self.calls.exists(), 'nothing ran for a bad request')


if __name__ == '__main__':
    unittest.main()
