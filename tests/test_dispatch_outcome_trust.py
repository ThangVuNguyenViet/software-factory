"""Outcome check after merge and earned autonomy (owner, 5 Dec 2026). Plain code: a day and a week after a merge, CI on main, a revert,
a later fix and the deploy's health decide good or bad; a bad outcome is friction (a retro). Trust per repo and kind of change: 10 clean
merges in a row offer, once, to skip the review page; any bad outcome revokes it; UI and risky kinds are never offered."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import outcome, trust  # noqa: E402

DAY = 24 * 3600


def fake_gh(runs=(), commits=(), prs=()):
    def gh(*args):
        if args[:2] == ('pr', 'view'):
            return json.dumps({'mergeCommit': {'oid': 'abc1234def'}})
        if args[0] == 'api' and 'check-runs' in args[1]:
            return json.dumps(list(runs))
        if args[0] == 'api' and 'commits?' in args[1]:
            return json.dumps(list(commits))
        if args[:2] == ('pr', 'list'):
            return json.dumps(list(prs))
        raise AssertionError(args)
    return gh


class Outcome(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        outcome.note_merge(self.state, 'a/b#7', 'a/b', '12', ['src/x.py'], 'backend', False, now=1000)
        self.said, self.bad = [], []

    def run_at(self, when, **gh):
        return outcome.run(self.state, {}, lambda t, text: self.said.append(text), lambda t, row, why: self.bad.append(why),
                           now=when, gh=fake_gh(**gh))

    def test_nothing_before_a_day_then_good_at_one_day_and_at_seven(self):
        self.assertEqual(self.run_at(1000 + DAY - 1), [])
        self.assertEqual(self.run_at(1000 + DAY, runs=[{'name': 'ci', 'conclusion': 'success'}]), [('a/b#7', '1d', 'good')])
        self.assertEqual(self.run_at(1000 + 2 * DAY), [])
        self.assertEqual(self.run_at(1000 + 7 * DAY), [('a/b#7', '7d', 'good')])
        self.assertEqual(self.said[0], 'outcome: good (the 1d check after the merge)')
        self.assertEqual(outcome.per_repo(self.state), {'a/b': {'good': 1}})

    def test_failed_ci_a_revert_or_a_later_fix_is_bad_and_starts_the_retro_once(self):
        got = self.run_at(1000 + DAY, runs=[{'name': 'test', 'conclusion': 'failure'}])
        self.assertTrue(got[0][2].startswith('bad (CI failed on main at abc1234de: test'))
        self.run_at(1000 + 7 * DAY, commits=['Revert "x" This reverts commit abc1234def.'])
        self.assertEqual(len(self.bad), 1)                         # bad stays bad; one retro
        self.assertIn('reverted', outcome.reverted('a/b', 'abc1234def', 0, fake_gh(commits=['This reverts commit abc1234def.'])))
        self.assertIn('PR #20', outcome.later_fix('a/b', 7, '12', ['src/x.py'], 0, fake_gh(prs=[
            {'number': 20, 'title': 'fix x', 'body': 'Fixes #7', 'mergedAt': AFTER, 'files': [{'path': 'src/x.py'}]}])))
        self.assertIsNone(outcome.later_fix('a/b', 7, '12', ['src/x.py'], 0, fake_gh(prs=[{'number': 21, 'title': 'fix y', 'files': [{'path': 'y.py'}]}])))


AFTER = '1970-01-02T00:00:00Z'      # merged a day after the task's PR (merged_at 1000 s after the epoch)
BEFORE = '1970-01-01T00:00:00Z'


class LaterFix(unittest.TestCase):
    """sf#918 (seen on #655): a later PR is this task's fix only when it names the task (#n) or the task's merge commit, and merged
    after the task's PR. Sharing a hub file such as bin/dispatch and a title with "fix" in it named PR #891 as the fix of #857."""
    FILES = ['bin/dispatch', 'dispatcher/frontdesk.py']

    def judged(self, *prs):
        row = {'pr': '857', 'files': self.FILES, 'merged_at': 1000, 'merge_commit': 'abc1234def567'}
        gh = fake_gh(prs=prs)
        return outcome.judge('a/b#655', row, None, gh)

    def test_a_later_fix_that_only_shares_a_hub_file_is_not_this_tasks_fix(self):
        self.assertEqual(self.judged({'number': 891, 'title': 'sf#874: a conflict fix that joins code carries a joint test', 'body': 'Closes #874',
                                      'mergedAt': AFTER, 'files': [{'path': 'bin/dispatch'}]}), [])

    def test_a_later_pr_that_says_it_fixes_the_task_is_its_fix(self):
        got = self.judged({'number': 900, 'title': 'fix the router hand-off', 'body': 'Fixes #655', 'mergedAt': AFTER, 'files': [{'path': 'x.py'}]})
        self.assertEqual(len(got), 1)
        self.assertIn('PR #900', got[0])

    def test_a_later_pr_that_names_the_merge_commit_is_its_fix(self):
        got = self.judged({'number': 901, 'title': 'fix a regression', 'body': 'abc1234 broke the hand-off', 'mergedAt': AFTER, 'files': []})
        self.assertEqual(len(got), 1)
        self.assertIn('PR #901', got[0])

    def test_a_pr_merged_before_the_task_is_never_its_fix(self):
        self.assertEqual(self.judged({'number': 850, 'title': 'fix #655 first try', 'body': 'Fixes #655', 'mergedAt': BEFORE,
                                      'files': [{'path': 'bin/dispatch'}]}), [])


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
