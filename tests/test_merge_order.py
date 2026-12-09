"""#758 (ADR 0035): GitHub's branch update before the implementor, and one approved merge at a time per repo, oldest first."""

import sys
import unittest
from types import SimpleNamespace
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, merge  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import Dispatch  # noqa: E402

REPO = 'acme/app'
HEAD = 'a' * 40


class BranchUpdate(unittest.TestCase):
    """GitHub's REST answers for PUT /repos/{repo}/pulls/{n}/update-branch: 202 Accepted, or 422 with its message."""

    def setUp(self):
        self.saved = ledger.gh
        self.addCleanup(setattr, ledger, 'gh', self.saved)
        self.calls = []

    def answer(self, err=None):
        def gh(*args):
            self.calls.append(args)
            if err:
                raise ledger.GhError(err)
            return '{"message": "Updating pull request branch.", "url": "https://github.com/acme/app/pull/12"}'
        ledger.gh = gh

    def test_github_accepts_the_update_never_pinned_to_a_head(self):
        self.answer()       # owner, 7 Dec 2026 (main's fb3ac93): nothing in the merge path is pinned to a head
        self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'updated')
        self.assertEqual(self.calls, [('api', '-X', 'PUT', f'repos/{REPO}/pulls/12/update-branch')])

    def test_a_merge_conflict_is_a_real_overlap(self):
        self.answer('gh: merge conflict between base and head (HTTP 422)')
        self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'conflict')

    def test_any_other_refusal_is_a_failure(self):
        for err in ('gh: expected_head_sha does not match the head of the pull request (HTTP 422)', 'HTTP 502', 'HTTP 403: Resource not accessible'):
            with self.subTest(err=err):
                self.answer(err)
                self.assertEqual(merge.update_branch(REPO, 12, HEAD), 'failed')


def task(number, pr, repo=REPO, step='merge-gate', approved=True, head=None, body='', **arts):
    return SimpleNamespace(id=f'{repo}#{number}', repo=repo, number=number, step=step, approvals=frozenset({'grill'} | ({'merge'} if approved else set())),
                           artifacts={'pr': str(pr), **{k.replace('_', '-'): v for k, v in arts.items()}}, stopped=False, held=False,
                           head=head, body=body)


class MergeTurn(unittest.TestCase):
    """The owner's rule (7 Dec 2026): approved merges one at a time per repo, oldest first."""

    def test_the_oldest_approved_pr_of_a_repo_merges_first(self):
        old, new = task(8, 12), task(7, 13)
        tasks = [new, old]
        self.assertIsNone(merge.turn(old, tasks))
        self.assertIn('PR #12', merge.turn(new, tasks) or '')
        self.assertTrue((merge.turn(new, tasks) or '').startswith(merge.TURN_WAIT))

    def test_one_merge_per_repo_per_tick(self):
        self.assertIn('merged', merge.turn(task(8, 12), [task(8, 12)], merged={REPO}) or '')
        self.assertIsNone(merge.turn(task(8, 12), [task(8, 12)], merged={'acme/other'}))

    def test_another_repo_or_a_pr_not_approved_at_the_merge_gate_holds_nothing_up(self):
        new = task(7, 13)
        for old in (task(8, 12, repo='acme/other'), task(8, 12, approved=False), task(8, 12, step='verify')):
            with self.subTest(old=old):
                self.assertIsNone(merge.turn(new, [new, old]))

    def test_an_older_pr_that_cannot_merge_first_holds_nothing_up(self):
        new = task(7, 13)
        stopped, held = task(8, 12), task(9, 11)
        stopped.stopped, held.held = True, True
        cases = {'stopped': stopped, 'held': held,
                 'stacked on it': task(8, 12, stack_on=f'{REPO}#7'),
                 'blocked by it (prose)': task(8, 12, **{'prose_linked_acme/app#7': 'native'}),
                 'blocked by it (section)': task(8, 12, body='## Blocked by\n\n- #7\n'),
                 'failed three times': task(8, 12, head='c' * 40, **{'merge_fails_' + 'c' * 12: '3'})}
        for name, old in cases.items():
            with self.subTest(name):
                self.assertIsNone(merge.turn(new, [new, old]))


class MergeTurnCritic(unittest.TestCase):
    """Critic of PR #785 (Must-Fix): an older approved PR that cannot merge first never holds a newer one up."""

    def test_an_older_pr_waiting_on_a_third_ticket_holds_nothing_up(self):
        base, new = task(5, 10, step='build'), task(7, 13)
        for name, old in {'stacked on an open base': task(8, 12, stack_on=f'{REPO}#5', stack_base_pr='10'),
                          'blocked by an open ticket': task(8, 12, body='## Blocked by\n\n- #5\n')}.items():
            with self.subTest(name):
                self.assertIsNone(merge.turn(new, [base, new, old]))

    def test_a_docs_only_pr_keeps_only_the_one_per_tick_limit(self):
        docs = task(7, 13, approved=False)
        docs.docs_only = True
        self.assertIsNone(merge.turn(docs, [docs, task(8, 12)]))
        self.assertIn('merged', merge.turn(docs, [docs], merged={REPO}) or '')


class OneMergeAtATime(Dispatch):
    """Two approved PRs of one repo at the merge gate, through bin/dispatch: one merge per tick, the older PR first."""

    def approved(self, number, pr_number, arts=None):
        return issue(number=number, step='merge-gate', labels=['approved:grill', 'approved:merge'], title=f'Task {number}',
                     comments=[{**block([worker('build', 'build')], {'pr': str(pr_number), 'review-page': '/tmp/page', **(arts or {})}),
                                'url': f'https://x/issues/{number}#issuecomment-{number}55'}])

    def test_an_older_pr_waiting_on_the_owner_after_three_failed_merges_holds_nothing_up(self):
        # second critic of PR #785: the tick's task list has no head, so the three-failures exemption never applied
        self.seed(self.approved(8, 12, {f'merge-fails-{"a" * 12}': '3'}), self.approved(7, 13), prs={'12': pr(), '13': pr(head='b' * 40)})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c[3] for c in self.calls('gh', 'pr', 'merge')], ['13'], done.stdout)

    def test_the_older_pr_merges_this_tick_and_the_newer_one_next_tick(self):
        self.seed(self.approved(7, 13), self.approved(8, 12), prs={'12': pr(), '13': pr(head='b' * 40)})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c[3] for c in self.calls('gh', 'pr', 'merge')], ['12'])
        waits = [a for a in self.actions(done) if a['task'] == f'{REPO}#7' and a['action'] == 'wait']
        self.assertTrue(waits and 'PR #12' in waits[0]['why'], done.stdout)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([c[3] for c in self.calls('gh', 'pr', 'merge')], ['12', '13'])


if __name__ == '__main__':
    unittest.main()
