"""libexec/chrome-open: one Chrome tab per page (owner, 6 Dec 2026). Fakes stand in for osascript and open: the owner's Chrome is never
touched by a test."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'libexec' / 'chrome-open'


class ChromeOpen(unittest.TestCase):
    def run_with(self, url, tabs):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / 'log'
            fake_osa = Path(tmp) / 'osa'
            # the fake answers like the AppleScript: "reused" when an open tab is the same page as the key ($3)
            fake_osa.write_text('#!/bin/sh\ncat >/dev/null\nfor t in ' + ' '.join(f"'{t}'" for t in tabs) +
                                '; do case "$t" in "$3"|"$3/"*|"$3?"*|"$3#"*) echo "osa $2" >> ' + str(log) + '; echo reused; exit 0;; esac; done\necho none\n')
            fake_open = Path(tmp) / 'open'
            fake_open.write_text('#!/bin/sh\necho "open $*" >> ' + str(log) + '\n')
            for f in (fake_osa, fake_open):
                f.chmod(0o755)
            env = dict(os.environ, CHROME_OPEN_OSASCRIPT=str(fake_osa), CHROME_OPEN_OPEN=str(fake_open))
            subprocess.run(['sh', str(SCRIPT), url], env=env, check=True)
            return log.read_text().strip()

    def test_a_grill_page_already_open_on_its_port_reuses_that_tab(self):
        self.assertEqual(self.run_with('http://127.0.0.1:52530/?t=new', ['http://127.0.0.1:52530/?t=old']), 'osa http://127.0.0.1:52530/?t=new')

    def test_a_new_port_opens_a_tab(self):
        self.assertEqual(self.run_with('http://127.0.0.1:52531/', ['http://127.0.0.1:52530/']), "open -g -a Google Chrome http://127.0.0.1:52531/")

    def test_each_ask_page_on_the_shared_ask_server_keeps_its_own_tab(self):
        out = self.run_with('http://localhost:54279/k/ask/gate-2', ['http://localhost:54279/k/ask/gate-1'])
        self.assertTrue(out.startswith('open -g -a'))

    def test_a_longer_port_with_the_same_prefix_is_not_the_same_page(self):
        out = self.run_with('http://127.0.0.1:4173/', ['http://127.0.0.1:41730/'])
        self.assertTrue(out.startswith('open -g -a'))


if __name__ == '__main__':
    unittest.main()
