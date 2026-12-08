"""sf#893 (carehub#1290 T7, owner q8 "accept A"): a PR left 2 days is brought up to date by its implementor, or closed by the loop with a
note. Driven through bin/dispatch tick with the fake gh and orca of test_dispatch_tracer: GitHub's open PR list (draft flag, branch, the
head commit's date) is the fixture; the tests read the handoffs sent and the PRs closed."""

import json
import sys
import time
import urllib.request
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage  # noqa: E402
from test_dispatch_merge import HEAD1, HEAD2, block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

DAY = 86400
IMPLEMENTOR = 'dispatch:ctx_aaaaaaaaaaaa'


def iso(seconds_ago: float) -> str:
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(time.time() - seconds_ago))


def open_pr(number=12, head=HEAD1, age_days=2.1, draft=False, branch='ThangVuNguyenViet/app-7-build'):
    """One row of `gh pr list --json number,isDraft,headRefName,headRefOid,commits` as GitHub gives it."""
    return {'number': number, 'isDraft': draft, 'headRefName': branch, 'headRefOid': head, 'mergeable': 'MERGEABLE',
            'commits': [{'oid': 'c' * 40, 'committedDate': iso(9 * DAY)}, {'oid': head, 'committedDate': iso(age_days * DAY)}]}


class StalePr(Dispatch):
    def setUp(self):
        super().setUp()
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['stale_pr'] = {'repos': [REPO], 'days': 2, 'close_after_days': 1}
        self.config.write_text(yaml.safe_dump(data))

    def seed_task(self, step='build', labels=(), arts=None, row=None, workers=None):
        labels = ['approved:grill', *labels]
        made = issue(step=step, labels=labels, comments=[block(workers if workers is not None else [worker('build', 'build')],
                                                               {'pr': '12', **(arts or {})})])
        self.seed(made, prs={'12': pr()})
        self.set_prs([row or open_pr()])

    def set_prs(self, rows):
        db = self.db()
        db['all_prs'] = rows
        self.state_file.write_text(__import__('json').dumps(db))

    def handoffs(self):
        return [c for c in self.calls('orca', 'orchestration', 'send') if IMPLEMENTOR in c and 'handoff' in c
                and 'up to date' in c[c.index('--subject') + 1]]

    def closes(self):
        return self.calls('gh', 'pr', 'close')

    def tick(self):
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def test_a_two_day_old_pr_sends_its_implementor_one_handoff_not_one_per_tick(self):
        self.seed_task(step='verify')
        self.tick()
        self.tick()
        self.tick()
        sent = self.handoffs()
        self.assertEqual(len(sent), 1, self.calls('orca', 'orchestration', 'send'))
        body = Path(sent[0][sent[0].index('--body-file') + 1]).read_text()
        self.assertIn('#12', body)
        self.assertIn('origin/main', body)
        self.assertEqual(self.closes(), [])

    def test_a_pr_younger_than_two_days_is_left_alone(self):
        self.seed_task(row=open_pr(age_days=1.5))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_three_day_stale_pr_a_day_after_its_handoff_is_closed_once_with_its_note(self):
        asked = str(int(time.time() - 25 * 3600))
        self.seed_task(arts={f'stale-asked-{HEAD1[:12]}': asked}, row=open_pr(age_days=3.1))
        self.tick()
        self.tick()
        closed = self.closes()
        self.assertEqual(len(closed), 1, closed)
        note = closed[0][closed[0].index('--comment') + 1]
        self.assertIn('2 days', note)
        self.assertIn('main', note)
        self.assertIn('needs:owner', self.labels())          # the open ticket waits for the owner, never restarts on its own
        self.assertEqual([a['kind'] for a in askpage.open_asks(self.home)], ['stopped'])
        self.assertEqual(self.handoffs(), [])

    def test_send_back_on_the_owners_page_reopens_the_pr_and_tells_the_implementor(self):
        # ADR 0034: the owner's click on the stopped task's page, through the ask server, to the PR and the implementor's message
        asked = str(int(time.time() - 25 * 3600))
        self.seed_task(arts={f'stale-asked-{HEAD1[:12]}': asked}, row=open_pr(age_days=3.1))
        self.tick()
        ask = next(a for a in askpage.all_asks(self.home) if a['kind'] == 'stopped')
        url = json.loads(askpage.info_file(self.home).read_text())['url']
        req = urllib.request.Request(f'{url}ask/{ask["id"]}/answer', json.dumps({'label': 'Send back', 'text': ''}).encode(),
                                     {'content-type': 'application/json'})
        self.assertTrue(json.loads(urllib.request.urlopen(req, timeout=60).read())['ok'])
        self.assertEqual([c[3] for c in self.calls('gh', 'pr', 'reopen')], ['12'])
        self.assertNotIn('needs:owner', self.labels())
        told = [c for c in self.calls('orca', 'orchestration', 'send') if IMPLEMENTOR in c and 'PR #12' in c[c.index('--subject') + 1]]
        self.assertEqual(len(told), 1, self.calls('orca', 'orchestration', 'send'))
        self.assertIn('origin/main', Path(told[0][told[0].index('--body-file') + 1]).read_text())

    def test_a_handoff_less_than_a_day_old_does_not_close_the_pr(self):
        asked = str(int(time.time() - 20 * 3600))
        self.seed_task(arts={f'stale-asked-{HEAD1[:12]}': asked}, row=open_pr(age_days=2.9))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_new_head_after_the_handoff_is_not_closed(self):
        asked = str(int(time.time() - 30 * 3600))
        self.seed_task(arts={f'stale-asked-{HEAD1[:12]}': asked}, row=open_pr(head=HEAD2, age_days=0.2))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_pr_at_the_owners_merge_gate_is_untouched(self):
        self.seed_task(step='merge-gate', arts={'review-page': '/tmp/page'}, row=open_pr(age_days=5))
        self.tick()
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_draft_pr_is_untouched(self):
        self.seed_task(row=open_pr(age_days=5, draft=True))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_task_stopped_for_the_owner_is_untouched(self):
        self.seed_task(labels=['needs:owner'], row=open_pr(age_days=5))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_stale_pr_whose_task_is_closed_is_closed_with_a_note_naming_the_task(self):
        closed = issue(number=8, step='build', labels=['approved:grill'])
        closed['closed'] = True
        self.seed(closed, prs={})
        self.set_prs([open_pr(number=31, branch='ThangVuNguyenViet/app-8-build', age_days=2.5)])
        self.tick()
        self.tick()
        got = self.closes()
        self.assertEqual([c[3] for c in got], ['31'], got)
        self.assertIn('#8', got[0][got[0].index('--comment') + 1])

    def test_a_stale_pr_that_is_no_task_is_left_alone(self):
        other = issue(number=9, step='build', labels=['approved:grill'])
        other['closed'] = True
        other['labels'] = []            # a closed issue that was never a dispatcher task
        self.seed(other, prs={})
        self.set_prs([open_pr(number=40, branch='someone/app-9-build', age_days=4), open_pr(number=41, branch='hotfix', age_days=4)])
        self.tick()
        self.assertEqual(self.closes(), [])

    def test_a_repo_off_the_pilot_list_is_untouched(self):
        import yaml
        data = yaml.safe_load(self.config.read_text())
        data['stale_pr'] = {'repos': ['Braise-Lab/carehub']}
        self.config.write_text(yaml.safe_dump(data))
        self.seed_task(row=open_pr(age_days=5))
        self.tick()
        self.assertEqual((self.handoffs(), self.closes()), ([], []))

    def test_a_gone_implementor_is_replaced_once_and_the_handoff_reaches_the_new_session(self):
        self.seed_task(step='verify')
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}})['deleted'] = ['ctx_aaaaaaaaaaaa']
        self.state_file.write_text(__import__('json').dumps(db))
        self.tick()
        self.tick()
        starts = [c for c in self.starts() if c[c.index('--name') + 1] == 'app-7-build']
        self.assertEqual(len(starts), 1, self.starts())
        new = 'dispatch:' + next(iter(self.db()['orca']['workers']))
        sent = [c for c in self.calls('orca', 'orchestration', 'send') if 'handoff' in c and 'up to date' in c[c.index('--subject') + 1]]
        self.assertEqual([c[c.index('--to') + 1] for c in sent], [new], self.calls('orca', 'orchestration', 'send'))

if __name__ == '__main__':
    unittest.main()
