"""Owner, 7 Dec 2026: any work may go the ad hoc way, a worker can do anything. A PR merged outside the dispatcher (a worker, the
owner) closes its task and cleans up as after the dispatcher's own merge; one with no owner Merge on record is flagged on the issue."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402


class HandMerge(Dispatch):
    def seed_merged(self, step, labels=()):
        comments = [block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]
        self.seed(issue(number=7, step=step, labels=['approved:grill', *labels], comments=comments), prs={'12': dict(pr(), state='MERGED')})

    def test_a_pr_merged_by_hand_with_the_owners_merge_closes_the_task_quietly(self):
        self.seed_merged('merge-gate', labels=['approved:merge'])
        done = self.run_cli('tick')
        acts = [a for a in self.actions(done) if a['action'] != 'end-session']
        self.assertEqual([(a['action'], a.get('via')) for a in acts], [('merge', 'hand')], done.stderr)
        self.assertTrue(next(i for i in self.db()['issues'] if str(i['number']) == '7').get('closed'))

    def test_a_pr_merged_by_hand_without_the_owners_merge_is_flagged_and_still_closed(self):
        self.seed_merged('build')
        done = self.run_cli('tick')
        acts = [a['action'] for a in self.actions(done) if a['action'] != 'end-session']
        self.assertEqual(acts[:2], ['flag', 'merge'], done.stderr)
        self.assertTrue(any('no owner Merge on record' in ' '.join(map(str, c)) for c in self.calls('gh', 'issue', 'comment')))


class MergedIntoAnotherBranch(Dispatch):
    """sf#873, ADR 0044 (owner, 8 Dec 2026, Q2 A): #688 merged into #663's open branch and #679 closed with its code off main. A PR merged
    into a branch other than main does not close its task; the issue says where the change is; the task is done when it reaches main."""

    def seed_merged_into(self, base):
        comments = [block([worker('build', 'build')], {'pr': '12', 'review-page': '/tmp/page'})]
        self.seed(issue(number=7, step='merge-gate', labels=['approved:grill', 'approved:merge'], comments=comments),
                  prs={'12': dict(pr(), state='MERGED', base=base), '20': dict(pr(head='c' * 40), branch='me/b')})
        db = self.db()
        db['all_prs'] = [{'number': 20, 'headRefName': 'me/b', 'state': 'OPEN'}]
        self.state_file.write_text(__import__('json').dumps(db))

    def issue7(self):
        return next(i for i in self.db()['issues'] if i['number'] == 7)

    def test_a_merge_into_another_branch_keeps_the_task_open_and_says_where_the_change_is(self):
        self.seed_merged_into('me/b')
        self.run_cli('tick')
        self.assertFalse(self.issue7().get('closed'))
        said = [c['body'] for c in self.issue7()['comments'] if 'not main' in c['body']]
        self.assertEqual(len(said), 1, [c['body'][:200] for c in self.issue7()['comments']])
        self.assertIn('merged into me/b (PR #20), not main', said[0])
        self.run_cli('tick')                                  # said once, still open
        self.assertEqual(len([c for c in self.issue7()['comments'] if 'not main' in c['body']]), 1)
        self.assertFalse(self.issue7().get('closed'))

    def test_it_is_done_when_the_change_reaches_main(self):
        self.seed_merged_into('me/b')
        self.run_cli('tick')
        db = self.db()
        db['on_main'] = ['a' * 40]                            # PR #20 merged into main, and with it PR #12's head
        self.state_file.write_text(__import__('json').dumps(db))
        self.run_cli('tick')
        self.assertTrue(self.issue7().get('closed'))

    def test_a_merge_into_main_closes_the_task_as_before(self):
        self.seed_merged_into('main')
        self.run_cli('tick')
        self.assertTrue(self.issue7().get('closed'))
        self.assertFalse([c for c in self.issue7()['comments'] if 'not main' in c['body']])


if __name__ == '__main__':
    unittest.main()
