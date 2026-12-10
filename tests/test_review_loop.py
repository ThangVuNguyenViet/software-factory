"""ADR 0046 (owner, 9 Dec 2026): "1. implementor is Sonnet 2. Opus review is a must, max 3 rounds." The verify step is the review loop:
a fresh Opus reviewer worker per PR, its GitHub review read by the dispatcher, request changes back to the Sonnet implementor, approve or
the third round to the merge gate. Driven through bin/dispatch with the fake gh and orca of test_dispatch_tracer."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger  # noqa: E402
from test_dispatch_merge import HEAD2, OTHER, block, issue, pr  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

BUILD = 'ctx_bbbbbbbbbbbb'


def implementor():
    return {'dispatch': BUILD, 'run': 'run_0123456789ab', 'machine': 'local', 'role': 'build', 'step': 'build', 'sent': ['build'], 'done': True}


class ReviewLoop(Dispatch):
    def at_verify(self, comments=(), reviews=()):
        self.seed(issue(step='verify', labels=['approved:grill'], comments=[block([implementor()], {'pr': '12'}), *comments]),
                  prs={'12': {**pr(), 'reviews': list(reviews)}})

    def sends_to(self, ctx):
        return [Path(c[c.index('--body-file') + 1]).read_text() for c in self.calls('orca', 'orchestration', 'send') if f'dispatch:{ctx}' in c]

    def reviewer(self):
        refs = [w for w in ledger.parse_task(REPO, self.db()['issues'][0]).workers if w.role == 'review']
        self.assertEqual(len(refs), 1, refs)
        return refs[0]

    def review(self, state, body=''):
        db = self.db()
        db['prs']['12'].setdefault('reviews', []).append({'state': state, 'commit_id': db['prs']['12']['head'], 'body': body})
        self.state_file.write_text(json.dumps(db))

    def push(self, head, diff):
        """The implementor pushes a fix and reports it, as its message says."""
        db = self.db()
        db['prs']['12'].update(head=head, diff=diff)
        self.state_file.write_text(json.dumps(db))
        self.evidenced('12')
        return self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12')

    def test_a_pr_gets_exactly_one_reviewer_an_opus_worker_of_its_own(self):
        self.at_verify()
        first = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('role')) for a in self.actions(first)], [('start-worker', 'review')], first.stderr)
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'], again.stderr)
        [start] = self.starts()
        self.assertEqual((start[start.index('--model') + 1], start[start.index('--effort') + 1]), ('anthropic/claude-opus-5-5', 'medium'))
        brief = Path(start[start.index('--spec-file') + 1]).read_text()
        self.assertIn('gh pr review 12', brief)
        self.assertNotEqual(self.reviewer().dispatch, BUILD)
        self.assertEqual(self.sends_to(BUILD), [], 'the implementor starts no reviewer and is told nothing')

    def test_request_changes_goes_back_to_the_implementor_and_the_same_reviewer_reviews_the_new_head(self):
        self.at_verify()
        self.run_cli('tick')
        reviewer = self.reviewer().dispatch
        self.review('CHANGES_REQUESTED', 'Must-Fix: a.py:1 sets x to the wrong value')
        back = self.run_cli('tick')
        self.assertIn(('move', 'build'), [(a['action'], a.get('to')) for a in self.actions(back)], back.stdout + back.stderr)
        [told] = self.sends_to(BUILD)
        self.assertIn('requested changes on PR #12', told)
        self.worker(reviewer, state='succeeded', stage='settled', liveness='exited', finishedAt=1)    # its round-1 turn ended long ago
        done = self.push(HEAD2, OTHER)
        self.assertEqual(done.returncode, 0, done.stderr)
        tick = self.run_cli('tick')
        self.assertIn('step:verify', self.labels(), tick.stdout + tick.stderr)
        self.assertEqual(len(self.starts()), 1, 'no second reviewer')
        [again] = self.sends_to(reviewer)
        self.assertIn(f'new head {HEAD2[:8]}', again)
        self.assertIn('round 2 of at most 3', again)

    def test_approve_opens_the_merge_gate_with_the_reviewers_page(self):
        self.at_verify()
        self.run_cli('tick')
        page = self.run_cli('worker-done', f'{REPO}#7', '--role', 'review', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(page.returncode, 0, page.stderr)
        self.review('APPROVED')
        done = self.run_cli('tick')
        self.assertIn('step:merge-gate', self.labels(), done.stdout + done.stderr)
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)], done.stdout)

    def test_the_third_request_changes_opens_the_merge_gate_with_its_findings(self):
        rounds = [{'state': 'CHANGES_REQUESTED', 'commit_id': 'c' * 40, 'body': 'Must-Fix 1'},
                  {'state': 'CHANGES_REQUESTED', 'commit_id': 'd' * 40, 'body': 'Must-Fix 2'}]
        returns = [{'body': f'dispatch: verify -> build: the reviewer requested changes at head {h * 8} (round {n} of 3)',
                    'url': f'https://x/issues/7#issuecomment-{90 + n}'} for n, h in ((1, 'c'), (2, 'd'))]
        self.at_verify(returns, rounds)
        self.run_cli('tick')        # the reviewer of this head starts (the earlier reviewer's run is not on this issue)
        page = self.run_cli('worker-done', f'{REPO}#7', '--role', 'review', '--pr', '12', '--review-page', self.built_page())
        self.assertEqual(page.returncode, 0, page.stderr)
        self.review('CHANGES_REQUESTED', 'Must-Fix 3: still open')
        done = self.run_cli('tick')
        moved = [a for a in self.actions(done) if a['action'] == 'move']
        self.assertEqual(moved[0].get('to'), 'merge-gate', done.stdout + done.stderr)
        self.assertIn('step:merge-gate', self.labels())
        self.assertNotIn('needs:owner', self.labels(), 'review rounds are not rework returns')
        self.assertIn('gate-open', [a['action'] for a in self.actions(done)], done.stdout)
        note = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('dispatch: verify -> merge-gate')]
        self.assertIn('open findings on the review page', note[-1])

    def test_a_comment_review_with_a_verdict_line_counts_on_a_pr_of_the_same_account(self):
        # GitHub refuses approve and request changes on a PR opened by the reviewer's own account
        self.at_verify()
        self.run_cli('tick')
        self.review('COMMENTED', 'Verdict: request changes\n\nMust-Fix: a.py:1')
        done = self.run_cli('tick')
        self.assertIn(('move', 'build'), [(a['action'], a.get('to')) for a in self.actions(done)], done.stdout + done.stderr)

    def test_a_plain_comment_is_no_verdict(self):
        self.at_verify()
        self.run_cli('tick')
        self.review('COMMENTED', 'Looking at a.py now')
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['wait'], done.stdout)


if __name__ == '__main__':
    unittest.main()
