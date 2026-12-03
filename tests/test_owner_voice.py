"""owner-voice helper: appends dated before/after pairs to the voice file, counts them, marks a summary. Plain code, no model."""

import importlib.util
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / 'skills' / 'owner-voice' / 'scripts' / 'add_pair.py'
spec = importlib.util.spec_from_file_location('add_pair', SCRIPT)
add_pair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(add_pair)


class AddPair(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.file = self.dir / 'voice' / 'owner.md'

    def test_strings_become_a_dated_numbered_pair(self):
        n = add_pair.append_pair(self.file, 'Long draft.', 'Short.', where='landing', why='cut', today='2026-12-03')
        self.assertEqual(n, 1)
        text = self.file.read_text()
        self.assertIn('### Pair 1 · 2026-12-03 · landing', text)
        self.assertIn('> Long draft.', text)
        self.assertIn('> Short.', text)
        self.assertIn('Why: cut', text)

    def test_two_file_paths_are_read(self):
        before, after = self.dir / 'b.txt', self.dir / 'a.txt'
        before.write_text('line one\nline two\n')
        after.write_text('one line\n')
        add_pair.append_pair(self.file, str(before), str(after))
        text = self.file.read_text()
        self.assertIn('> line one\n> line two', text)
        self.assertIn('> one line', text)

    def test_numbering_continues_and_status_counts_pending(self):
        for i in range(3):
            add_pair.append_pair(self.file, f'b{i}', f'a{i}')
        self.assertEqual(add_pair.status(self.file), '3 pairs, 3 not yet summarised.')
        add_pair.mark_summarised(self.file)
        add_pair.append_pair(self.file, 'b', 'a')
        self.assertEqual(add_pair.status(self.file), '4 pairs, 1 not yet summarised.')

    def test_status_says_summarise_at_ten(self):
        for i in range(10):
            add_pair.append_pair(self.file, f'b{i}', f'a{i}')
        self.assertIn('Summarise them into rules now.', add_pair.status(self.file))

    def test_existing_file_content_is_kept(self):
        self.file.parent.mkdir(parents=True)
        self.file.write_text('# Owner voice\n\n## Style rules\n\n- Short.')
        add_pair.append_pair(self.file, 'b', 'a')
        text = self.file.read_text()
        self.assertTrue(text.startswith('# Owner voice\n\n## Style rules\n\n- Short.\n'))
        self.assertIn('### Pair 1', text)

    def test_cli_needs_both_sides(self):
        with self.assertRaises(SystemExit):
            add_pair.main(['only-one', '--file', str(self.file)])


if __name__ == '__main__':
    unittest.main()
