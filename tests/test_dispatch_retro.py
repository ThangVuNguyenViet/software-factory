"""#561, ADR 0025 (owner, 5 Dec 2026, restored): on merge the dispatcher starts one short retro session for a task with friction and
for about one in five of the rest; its brief names the design and implementor sessions and the PR, sends lessons to GOD's wiki and the
cause of any friction to `dispatch file-change`, and opens no PR; a retro task gets no retro."""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import retro  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

SENT_BACK = {'body': 'dispatch: merge-gate -> build: sent back', 'url': 'https://x/issues/7#issuecomment-9'}
SAMPLED = 3     # crc32("acme/app#3") % 5 == 0; #7 is not sampled


class Retro(Dispatch):
    def merge(self, number=7, extra=(), labels=(), title='Add the export button', body='Export the table as CSV.'):
        comments = [block([worker('grill', 'grill')], {'pr': '12', 'review-page': '/tmp/page'}), *extra]
        self.seed(issue(number=number, step='merge-gate', labels=['approved:grill', *labels], title=title, body=body, comments=comments),
                  prs={'12': pr()})
        self.run_cli('approve', f'{REPO}#{number}', 'merge', '--answer', 'Merge')
        return self.run_cli('tick')

    def retro_starts(self):
        return [c for c in self.starts() if 'retro' in c[c.index('--name') + 1]]

    def test_a_clean_task_outside_the_sample_gets_no_retro(self):
        done = self.merge()
        self.assertEqual([a['action'] for a in self.actions(done) if a['action'] != 'end-session'], ['merge'], done.stderr)
        self.assertEqual(self.retro_starts(), [])

    def test_a_task_that_was_sent_back_gets_a_retro(self):
        done = self.merge(extra=[SENT_BACK])
        acts = self.actions(done)
        self.assertEqual([a['action'] for a in acts if a['action'] != 'end-session'], ['merge', 'start-retro'], done.stderr)
        self.assertIn('sent back', acts[1]['why'])
        self.assertEqual(self.started_names(), ['app-7-retro'])

    def test_a_clean_task_in_the_sample_gets_one(self):
        done = self.merge(number=SAMPLED)
        self.assertEqual([a['action'] for a in self.actions(done) if a['action'] != 'end-session'], ['merge', 'start-retro'], done.stderr)
        self.assertIn('sampled', self.actions(done)[1]['why'])

    def test_a_retro_task_gets_no_retro_even_with_friction(self):
        done = self.merge(extra=[SENT_BACK], labels=['retro'])
        self.assertEqual([a['action'] for a in self.actions(done) if a['action'] != 'end-session'], ['merge'])
        self.assertEqual(self.retro_starts(), [])

    def test_sample_zero_turns_the_sample_off_but_friction_still_counts(self):
        self.config.write_text(self.config.read_text().replace('sample: 5', 'sample: 0'))
        done = self.merge(number=SAMPLED)
        self.assertEqual([a['action'] for a in self.actions(done) if a['action'] != 'end-session'], ['merge'])
        done = self.merge(extra=[SENT_BACK])
        self.assertIn('start-retro', [a['action'] for a in self.actions(done) if a['action'] != 'end-session'])

    def test_the_brief_names_the_pr_the_session_and_the_primary_thread(self):
        self.merge(extra=[SENT_BACK])
        brief = next((self.home / 'briefs').glob('*-retro.md')).read_text()
        self.assertIn('gh pr view 12 -R acme/app', brief)
        self.assertIn('ctx_aaaaaaaaaaaa', brief)               # the primary thread of the task
        self.assertIn('~/.pi/agent/sessions/', brief)
        self.assertIn('sent back at the merge gate', brief)
        self.assertIn('libexec/god-wiki add', brief)
        self.assertIn('bin/dispatch file-change', brief)
        self.assertIn('--from retro:acme/app#7', brief)
        self.assertIn('You open no PR', brief)
        self.assertIn('No retro is ever run on a retro', brief)

    def test_an_issue_filed_by_a_retro_gets_no_retro(self):
        done = self.merge(extra=[SENT_BACK], body='Fix the cause.\n\nFrom: retro:acme/app#3.')
        self.assertEqual([a['action'] for a in self.actions(done) if a['action'] != 'end-session'], ['merge'])


class Friction(unittest.TestCase):
    def test_reasons_come_from_the_issue(self):
        c = lambda t: [{'body': t}]
        self.assertEqual(retro.friction(c('dispatch: merge-gate -> build: x')), ['sent back at the merge gate'])
        self.assertEqual(retro.friction(c('dispatch: verify -> build: x')), ['failed verify'])
        self.assertEqual(retro.friction(c('<!-- dispatch:should-fix {"sha": "x", "pr": "12", "head": null, "items": [], "must_fix": 1} -->')),
                         ['critic Must-Fix'])
        self.assertEqual(retro.friction([], labelled=True), ['friction label'])
        self.assertEqual(retro.friction(c('dispatch: build -> verify: ok')), [])

    def test_words_about_must_fix_in_a_comment_are_not_a_critic_must_fix(self):
        # sf#918: a state comment saying the critic approved with "no Must-Fix" was read as a Must-Fix
        c = lambda t: [{'body': t}]
        self.assertEqual(retro.friction(c('Done: critic approved eaa140b0, no Must-Fix; 3 Should-Fix recorded')), [])
        self.assertEqual(retro.friction(c('<!-- dispatch:should-fix {"sha": "x", "pr": "12", "head": null, "items": [], "must_fix": 0} -->')), [])

    def test_a_critic_must_fix_alone_starts_no_retro_but_rides_along_with_real_friction(self):
        """Owner, 7 Dec 2026: 15 of 22 retros came only from a critic Must-Fix, which is the critic doing its job; a retro is for work
        that slipped past it. The Must-Fix still names itself when another reason starts the retro, and the sample still applies."""
        from types import SimpleNamespace as T
        base = dict(retro=False, artifacts={'pr': '7'})
        never = next(f'acme/app#{n}' for n in range(1, 100) if not retro.sampled(f'acme/app#{n}', 5))
        self.assertEqual(retro.decide(T(id=never, friction=['critic Must-Fix'], **base), 5), (False, ''))
        self.assertEqual(retro.decide(T(id=never, friction=['sent back at the merge gate', 'critic Must-Fix'], **base), 5),
                         (True, 'friction: sent back at the merge gate, critic Must-Fix'))
        self.assertEqual(retro.decide(T(id=never, friction=['friction label'], **base), 5), (True, 'friction: friction label'))

    def test_the_pick_is_stable(self):
        self.assertEqual(retro.sampled('acme/app#3', 5), retro.sampled('acme/app#3', 5))
        self.assertFalse(retro.sampled('acme/app#3', 0))
        picked = sum(retro.sampled(f'acme/app#{n}', 5) for n in range(1, 501))
        self.assertTrue(70 <= picked <= 130, picked)           # about one in five


if __name__ == '__main__':
    unittest.main()
