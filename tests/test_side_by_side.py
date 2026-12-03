"""The side-by-side page builder refuses a `worse` row: the owner approves only when none is (research-and-product-design)."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BUILD = ROOT / 'skills' / 'research-and-product-design' / 'scripts' / 'side_by_side.py'
ROWS = ROOT / 'skills' / 'research-and-product-design' / 'references' / 'example-cms-2' / 'side-by-side' / 'rows.json'


class SideBySide(unittest.TestCase):
    def build(self, rows_path, out):
        return subprocess.run([sys.executable, str(BUILD), str(rows_path), str(out)], capture_output=True, text=True, check=False)

    def test_the_cms_2_rows_build_with_no_worse_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            done = self.build(ROWS, Path(tmp) / 'out.html')
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
            self.assertIn('4 better, 3 on par, 0 worse', done.stdout)

    def test_a_worse_row_or_an_empty_column_warns_and_the_page_is_built_anyway(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = json.loads(ROWS.read_text())
            data['rows'][0]['verdict'] = 'worse'
            data['rows'][1]['theirs_has'] = []
            for row in data['rows']:
                row['ours'] = str(ROWS.parent / row['ours'])
                row['theirs'] = [str(ROWS.parent / t) for t in row['theirs']]
            path = Path(tmp) / 'rows.json'
            path.write_text(json.dumps(data))
            done = self.build(path, Path(tmp) / 'out.html')
            self.assertEqual(done.returncode, 0)  # advisory since 2026-12-03 (owner)
            self.assertIn('worse than a competitor, so the owner may not approve yet: Campaigns', done.stdout)
            self.assertIn('theirs_has is empty', done.stdout)
            self.assertTrue((Path(tmp) / 'out.html').exists())


if __name__ == '__main__':
    unittest.main()
