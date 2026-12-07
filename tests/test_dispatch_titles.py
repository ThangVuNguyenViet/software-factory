"""sf#837 (ADR 0041, Q4): titles that broke the tick before (a path in #646's title, a bare #N in #643's, a hash, a long one) never
break it again: the tick completes, and every ask page and worker message subject it writes passes the readable-format check."""
import json
import unittest

from dispatcher import askpage, fmt
from tests.test_dispatch_tracer import REPO, Dispatch, StuckPrompt
from tests.test_dispatch_frontdesk import ORCA_WITH_ITEMS
from tests.test_dispatch_merge import block, issue as merge_issue, pr, worker
from tests.test_dispatch_rework import fail

TITLES = {
    'path': 'Cards refuse /Users/x/a.py in a title',
    'hash': 'Revert a1b2c3d4e5f before the merge',
    'bare #N': 'Fold #646 into this one',
    '200 characters': 'Long ' + 'title words ' * 17 + 'end',
}


class Titles(Dispatch):
    TRUST = StuckPrompt.TRUST
    stuck = StuckPrompt.stuck

    def subjects(self):
        return [c[c.index('--subject') + 1] for c in self.calls('orca', 'orchestration', 'send') if '--subject' in c]

    def check_readable(self, title):
        for ask in askpage.all_asks(self.home):
            for field in ('question', 'title'):
                self.assertEqual(fmt.check(ask[field]), [], f'{ask["kind"]} ask {field}: {ask[field]!r}')
        for subject in self.subjects():
            self.assertEqual(fmt.check(subject), [], subject)

    def test_a_stuck_worker_page(self):
        for name, title in TITLES.items():
            with self.subTest(name):
                self.setUp()
                self.stuck(self.TRUST)
                db = self.db()
                db['issues'][0]['title'] = title
                self.state_file.write_text(json.dumps(db))
                done = self.run_cli('tick')
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn('stuck', [a['action'] for a in self.actions(done) if a['task'] == f'{REPO}#7'])
                self.check_readable(title)

    def test_a_task_stopped_at_the_rework_cap(self):
        for name, title in TITLES.items():
            with self.subTest(name):
                self.setUp()
                (self.bin / 'orca').write_text(ORCA_WITH_ITEMS)
                ref = {**worker('build', 'build'), 'sent': ['build']}
                self.seed(merge_issue(step='build', labels=['approved:grill'], title=title,
                                      comments=[block([ref], {'pr': '12'}), *[fail(n) for n in range(3)]]), prs={'12': pr()})
                done = self.run_cli('tick')
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual([a['kind'] for a in askpage.all_asks(self.home)], ['stopped'])
                self.check_readable(title)


if __name__ == '__main__':
    unittest.main()
