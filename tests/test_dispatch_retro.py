"""#561 retro: no merge starts one (owner, 5 Dec 2026: a retro runs only when he asks); the brief for one he asks for names the
primary thread's session file and the PR; a retro task gets no retro."""

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger, retro, workers  # noqa: E402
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

    def test_no_merge_starts_a_retro(self):
        # owner, 5 Dec 2026: no automatic retro; a retro runs only when he asks for one
        for kwargs in ({}, {'extra': [SENT_BACK]}, {'number': SAMPLED}):
            done = self.merge(**kwargs)
            self.assertEqual([a['action'] for a in self.actions(done)], ['merge'], done.stderr)
        self.assertEqual(self.retro_starts(), [])

    def test_the_retro_brief_still_names_the_pr_the_session_and_the_primary_thread(self):
        # retro.brief stays for a retro the owner asks for
        task = ledger.parse_task(REPO, issue(step='done', comments=[block([worker('grill', 'grill')], {'pr': '12'}), SENT_BACK]))
        brief = workers.retro_brief(task, 'sent back at the merge gate')
        self.assertIn('gh pr view 12 -R acme/app', brief)
        self.assertIn('ctx_aaaaaaaaaaaa', brief)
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
