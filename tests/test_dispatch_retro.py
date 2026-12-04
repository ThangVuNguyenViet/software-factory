"""#561: on merge the dispatcher starts a retro worker for a task with friction and for about one in five of the rest; the worker's
brief names the primary thread's session file and the PR; a retro task gets no retro."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, retro  # noqa: E402
from test_dispatch_merge import HEAD1, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

SENT_BACK = {'body': 'dispatch: merge-gate -> build: sent back', 'url': 'https://x/issues/7#issuecomment-9'}
SAMPLED = 3     # crc32("acme/app#3") % 5 == 0; #7 is not sampled


class Retro(Dispatch):
    def merge(self, number=7, extra=(), labels=(), title='Add the export button'):
        comments = [block([worker('grill', 'grill')], {'pr': '12', 'review-page': '/tmp/page'}), *extra]
        self.seed(issue(number=number, step='merge-gate', labels=['approved:grill', *labels], title=title, comments=comments),
                  prs={'12': pr()})
        self.run_cli('approve', f'{REPO}#{number}', 'merge', '--answer', 'Merge')
        return self.run_cli('tick')

    def retro_starts(self):
        return [c for c in self.starts() if 'retro' in c[c.index('--name') + 1]]

    def test_a_clean_task_outside_the_sample_gets_no_retro(self):
        done = self.merge()
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge'], done.stderr)
        self.assertEqual(self.retro_starts(), [])

    def test_a_task_that_was_sent_back_gets_a_retro(self):
        done = self.merge(extra=[SENT_BACK])
        acts = self.actions(done)
        self.assertEqual([a['action'] for a in acts], ['merge', 'start-retro'], done.stderr)
        self.assertIn('sent back', acts[1]['why'])
        self.assertEqual(self.started_names(), ['app-7-retro'])

    def test_a_clean_task_in_the_sample_gets_one(self):
        done = self.merge(number=SAMPLED)
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge', 'start-retro'], done.stderr)
        self.assertIn('sampled', self.actions(done)[1]['why'])

    def test_a_retro_task_gets_no_retro_even_with_friction(self):
        done = self.merge(extra=[SENT_BACK], labels=['retro'])
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge'])
        self.assertEqual(self.retro_starts(), [])

    def test_sample_zero_turns_the_sample_off_but_friction_still_counts(self):
        self.config.write_text(self.config.read_text().replace('sample: 5', 'sample: 0'))
        done = self.merge(number=SAMPLED)
        self.assertEqual([a['action'] for a in self.actions(done)], ['merge'])
        done = self.merge(extra=[SENT_BACK])
        self.assertIn('start-retro', [a['action'] for a in self.actions(done)])

    def test_the_brief_names_the_pr_the_session_and_the_primary_thread(self):
        self.merge(extra=[SENT_BACK])
        brief = next((self.home / 'briefs').glob('*-retro.md')).read_text()
        self.assertIn('gh pr view 12 -R acme/app', brief)
        self.assertIn('ctx_aaaaaaaaaaaa', brief)               # the primary thread of the task
        self.assertIn('~/.pi/agent/sessions/', brief)
        self.assertIn('sent back at the merge gate', brief)
        self.assertIn('no retro is ever run on a retro', brief)


class Friction(unittest.TestCase):
    def test_reasons_come_from_the_issue(self):
        c = lambda t: [{'body': t}]
        self.assertEqual(retro.friction(c('dispatch: merge-gate -> build: x'), []), ['sent back at the merge gate'])
        self.assertEqual(retro.friction(c('dispatch: verify -> build: x'), []), ['failed verify'])
        self.assertEqual(retro.friction(c('Critic: Must-Fix 1'), []), ['critic Must-Fix'])
        self.assertEqual(retro.friction([], ['friction']), ['friction label'])
        self.assertEqual(retro.friction(c('dispatch: build -> verify: ok'), []), [])

    def test_the_pick_is_stable(self):
        self.assertEqual(retro.sampled('acme/app#3', 5), retro.sampled('acme/app#3', 5))
        self.assertFalse(retro.sampled('acme/app#3', 0))
        picked = sum(retro.sampled(f'acme/app#{n}', 5) for n in range(1, 501))
        self.assertTrue(70 <= picked <= 130, picked)           # about one in five


if __name__ == '__main__':
    unittest.main()
