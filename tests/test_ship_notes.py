"""The ship ledger's notes (loop/scripts/ledger.py): what a ship or merge script used to post as a PR comment, kept in the ledger instead
(owner, 2026-11-17: no PR or issue comments from scripts)."""

import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import ledger


class Notes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_the_latest_note_per_pr_and_kind_is_kept_and_a_cleared_one_drops(self):
        ledger.add_note('o/r', 7, 'merge-button', 'Waiting for a quick agent', head='a' * 40)
        ledger.add_note('o/r', 7, 'merge-button', 'A quick agent resolved it', head='b' * 40)
        ledger.add_note('o/r', 8, 'merge-button', 'Waiting for a quick agent')
        ledger.add_note('o/r', 8, 'merge-button', None)
        self.assertEqual([(n['pr'], n['text'], n['head']) for n in ledger.notes()], [(7, 'A quick agent resolved it', 'b' * 40)])

    def test_old_notes_and_broken_lines_are_left_out(self):
        ledger.add_note('o/r', 7, 'ship-merge', 'Merged', merged=True)
        with ledger.notes_path().open('a') as out:
            out.write('not json\n')
        later = datetime.now(ledger.UTC) + timedelta(days=ledger.NOTE_DAYS + 1)
        self.assertEqual(len(ledger.notes()), 1)
        self.assertEqual(ledger.notes(at=later), [])


if __name__ == '__main__':
    unittest.main()
