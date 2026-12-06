"""#652: the weekly page files each of the week's three biggest problems as a step:grill issue with its numbers, and never files the same
problem (repo, step, part) again within four weeks; the page links the issue either way."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import weekly  # noqa: E402

DAY = 24 * 3600
PROBLEM = {'repo': 'a/b', 'step': 'build', 'part': 'agent', 'value': 7200.0, 'share': 0.4, 'total': 18000.0, 'tasks': ['a/b#7', 'a/b#8']}


class FileProblems(unittest.TestCase):
    def test_filed_once_in_four_weeks_with_its_numbers(self):
        filed = []

        def file_change(state, repo, text, origin):
            filed.append((repo, text, origin))
            return {'ok': True, 'url': f'https://github.com/o/sf/issues/{len(filed)}'}

        with tempfile.TemporaryDirectory() as state:
            first = weekly.file_problems(state, [PROBLEM], 'o/sf', '2026-12-06', 1000.0, file_change)
            again = weekly.file_problems(state, [PROBLEM], 'o/sf', '2026-12-13', 1000.0 + 7 * DAY, file_change)
            later = weekly.file_problems(state, [PROBLEM], 'o/sf', '2027-01-03', 1000.0 + 28 * DAY, file_change)
        self.assertEqual([p['url'] for p in first + again + later],
                         ['https://github.com/o/sf/issues/1', 'https://github.com/o/sf/issues/1', 'https://github.com/o/sf/issues/2'])
        repo, text, origin = filed[0]
        self.assertEqual((repo, origin, len(filed)), ('o/sf', 'metrics weekly', 2))
        self.assertEqual(text.splitlines()[0], "Weekly metrics: build in a/b took 40% of the week's time")
        self.assertIn('2.0 h agent working, 40% of the week\'s 5.0 h', text)
        self.assertIn('- a/b#7\n- a/b#8', text)


if __name__ == '__main__':
    unittest.main()
