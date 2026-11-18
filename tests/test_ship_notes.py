"""The ship ledger's notes (loop/scripts/ledger.py): what a ship, merge or ready-gate script used to post as a PR comment, kept for the
loop's needs-review.md instead (owner, 2026-11-17: no PR or issue comments from scripts)."""

import json
import os
import subprocess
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
        ledger.add_note('o/r', 7, 'ready-gate', 'Not ready: no review', head='a' * 40)
        ledger.add_note('o/r', 7, 'ready-gate', 'Not ready: no map', head='b' * 40)
        ledger.add_note('o/r', 8, 'ready-gate', 'Not ready: no ticket')
        ledger.add_note('o/r', 8, 'ready-gate', None)
        self.assertEqual([(n['pr'], n['text'], n['head']) for n in ledger.notes()], [(7, 'Not ready: no map', 'b' * 40)])

    def test_a_merge_note_ends_the_ready_gate_note_but_a_conflict_note_does_not(self):
        ledger.add_note('o/r', 7, 'ready-gate', 'Not ready: no review')
        ledger.add_note('o/r', 7, 'merge-button', 'A quick agent resolves it')
        self.assertEqual({n['kind'] for n in ledger.notes()}, {'ready-gate', 'merge-button'})
        ledger.add_note('o/r', 7, 'ship-merge', 'Merged at abc', merged=True)
        self.assertEqual({n['kind'] for n in ledger.notes()}, {'merge-button', 'ship-merge'})

    def test_old_notes_and_broken_lines_are_left_out(self):
        ledger.add_note('o/r', 7, 'ship-merge', 'Merged', merged=True)
        with ledger.notes_path().open('a') as out:
            out.write('not json\n')
        later = datetime.now(ledger.UTC) + timedelta(days=ledger.NOTE_DAYS + 1)
        self.assertEqual(len(ledger.notes()), 1)
        self.assertEqual(ledger.notes(at=later), [])

    def test_the_node_writer_appends_the_same_line_the_ledger_reads(self):
        code = (
            "import { addNote } from './ship/notes.mjs';"
            "addNote({ repo: 'o/r', pr: '9', kind: 'ready-gate', head: 'c'.repeat(40), text: 'Not ready: no map' });"
        )
        subprocess.run(['node', '--input-type=module', '-e', code], cwd=ROOT, check=True)
        (note,) = ledger.notes()
        self.assertEqual((note['repo'], note['pr'], note['kind'], note['text']), ('o/r', 9, 'ready-gate', 'Not ready: no map'))
        self.assertEqual(json.loads(ledger.notes_path().read_text())['head'], 'c' * 40)


if __name__ == '__main__':
    unittest.main()
