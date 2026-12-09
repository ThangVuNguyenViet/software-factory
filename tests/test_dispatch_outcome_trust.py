"""Earned autonomy (owner, 5 Dec 2026). Trust per repo and kind of change: 10 clean merges in a row offer, once, to skip the review page;
a Send back or a bad verdict revokes it; UI and risky kinds are never offered. The post-merge outcome check is gone (an accepted loss,
ADR 0046 round 1 decision 6)."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import trust  # noqa: E402


class Trust(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)

    def test_kinds_come_from_the_files(self):
        k = lambda files, ui=(), risky=False: trust.kind_of(files, ui, risky)
        self.assertEqual(k(['tests/test_a.py', 'src/b.test.ts']), 'tests-only')
        self.assertEqual(k(['README.md', 'locales/vi.json']), 'copy-only')
        self.assertEqual(k(['package.json', 'pnpm-lock.yaml']), 'deps-bump')
        self.assertEqual(k(['config/app.yaml']), 'config')
        self.assertEqual(k(['src/app.tsx'], ui=['src/app.tsx']), 'UI')
        self.assertEqual(k(['src/auth/login.py']), 'risky')
        self.assertEqual(k(['db/x.sql'], risky=True), 'risky')
        self.assertEqual(k(['src/api.py']), 'backend')

    def test_ten_clean_merges_offer_once_skip_on_yes_and_a_bad_outcome_revokes(self):
        for n in range(9):
            trust.count(self.state, 'a/b', 'tests-only', True, f'a/b#{n}')
        self.assertEqual(trust.offers(self.state), [])
        trust.count(self.state, 'a/b', 'tests-only', True, 'a/b#9')
        self.assertEqual([(r, k) for r, k, _ in trust.offers(self.state)], [('a/b', 'tests-only')])
        self.assertIn('Skip the review page for a/b tests-only PRs and merge after CI?', trust.offer_question('a/b', 'tests-only'))
        trust.mark_offered(self.state, 'a/b', 'tests-only')
        self.assertEqual(trust.offers(self.state), [])                       # asked once
        self.assertFalse(trust.skips(self.state, 'a/b', 'tests-only'))      # only his Skip it turns it on
        trust.answer(self.state, 'a/b', 'tests-only', 'Skip it (recommended)')
        self.assertTrue(trust.skips(self.state, 'a/b', 'tests-only'))
        trust.count(self.state, 'a/b', 'tests-only', False, 'a/b#10', 'CI failed on main')
        self.assertFalse(trust.skips(self.state, 'a/b', 'tests-only'))

    def test_ask_again_after_20_and_a_send_back_resets(self):
        for n in range(10):
            trust.count(self.state, 'a/b', 'config', True, f'a/b#{n}')
        trust.mark_offered(self.state, 'a/b', 'config')
        trust.answer(self.state, 'a/b', 'config', 'Ask again after 20')
        for n in range(9):
            trust.count(self.state, 'a/b', 'config', True, f'a/b#x{n}')
        self.assertEqual(trust.offers(self.state), [])
        trust.count(self.state, 'a/b', 'config', True, 'a/b#x9')
        self.assertEqual(len(trust.offers(self.state)), 1)
        trust.count(self.state, 'a/b', 'config', False, 'a/b#y', 'sent back')
        self.assertEqual(trust.load(self.state)['a/b']['config']['clean'], 0)

    def test_ui_and_risky_are_never_offered_or_skipped(self):
        for n in range(30):
            trust.count(self.state, 'a/b', 'UI', True, f'a/b#{n}')
            trust.count(self.state, 'a/b', 'risky', True, f'a/b#{n}')
        self.assertEqual(trust.offers(self.state), [])
        trust.answer(self.state, 'a/b', 'UI', 'Skip it')
        self.assertFalse(trust.skips(self.state, 'a/b', 'UI'))


if __name__ == '__main__':
    unittest.main()
