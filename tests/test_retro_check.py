"""sdlc retro-check (sf#321, sf#322): a retro is done only when every recommendation is a ticket or a stated "won't do", the earlier
retros' recommendations were checked first, and a cost retro shows the gate ledger."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

CHECK = Path(__file__).resolve().parent.parent / 'libexec' / 'retro-check'

GOOD = """# Retro: gate waste (2026-11-20)

## Earlier recommendations

- retro-261118-1457-review-artifact-cost.md: "resume from the failed step" never became a ticket; now https://github.com/o/r/issues/9.

## Recommendations

1. Skip unchanged: https://github.com/o/r/issues/320
2. Take capture off the gate lock: o/r#12
   with a second line.
- won't do: a second machine, the owner keeps one Mac.
"""


class RetroCheck(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        (self.folder / 'retro-261118-1457-review-artifact-cost.md').write_text('# old\n')

    def check(self, text, name='retro-261120-0900-gate-waste.md'):
        path = self.folder / name
        path.write_text(text)
        return subprocess.run([sys.executable, str(CHECK), str(path)], text=True, capture_output=True, check=False)

    def test_a_retro_whose_recommendations_all_have_tickets_or_reasons_passes(self):
        done = self.check(GOOD)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_recommendation_with_no_ticket_or_reason_fails_and_is_named(self):
        done = self.check(GOOD + '3. Cache before screens per main sha\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn('Cache before screens per main sha', done.stderr)

    def test_a_bare_number_is_not_a_ticket_and_a_reason_must_follow_wont_do(self):
        done = self.check(GOOD + "- Resume from the failed step (#12)\n- won't do:\n")
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stderr.count('no ticket link'), 2)

    def test_each_earlier_retro_must_be_named_and_a_later_one_need_not(self):
        (self.folder / 'retro-261119-ao.md').write_text('# older\n')
        done = self.check(GOOD)
        self.assertEqual(done.returncode, 1)
        self.assertIn('retro-261119-ao.md', done.stderr)
        (self.folder / 'retro-261119-ao.md').unlink()
        (self.folder / 'retro-261121-later.md').write_text('# later\n')
        self.assertEqual(self.check(GOOD).returncode, 0)

    def test_missing_sections_fail(self):
        done = self.check('# Retro\n\n## Findings\n\n- slow\n')
        self.assertEqual(done.returncode, 1)
        self.assertIn('no `## Recommendations` section', done.stderr)
        self.assertIn('no `## Earlier recommendations` section', done.stderr)

    def test_a_cost_retro_needs_the_gate_ledger_table(self):
        cost = GOOD.replace('# Retro: gate waste', '# Retro: why the gate costs so much')
        done = self.check(cost)
        self.assertEqual(done.returncode, 1)
        self.assertIn('Gate ledger', done.stderr)
        table = '\n## Gate ledger\n\n| Repo | PR or branch | Gate runs |\n| --- | --- | --- |\n| o/r | PR 7 | 9 |\n'
        self.assertEqual(self.check(cost + table).returncode, 0)


if __name__ == '__main__':
    unittest.main()
