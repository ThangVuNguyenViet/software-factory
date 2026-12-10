"""software-factory work never waits on the owner (owner, 8 Dec 2026, dispatcher/selfrun.py): no grill page, no review page, the merge on
green checks at a verified head. A product repo keeps its owner pages. Fakes of test_dispatch_tracer."""

import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import ledger  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402
from test_dispatch_tracer import issue as tracer_issue  # noqa: E402


def issue(comments=(), **kw):
    """The tracer's issue (each approved:<gate> label with its answer comment) plus the workers block."""
    made = tracer_issue(**kw)
    made['comments'] += list(comments)
    return made

SF = 'ThangVuNguyenViet/software-factory'
DIFF = 'diff --git a/a.py b/a.py\n--- a/a.py\n+++ b/a.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n'
HEAD = 'a' * 40
URL = 'http://localhost:4317/?t=sf'


def block(workers=(), artifacts=None):
    body = ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': list(workers), 'artifacts': artifacts or {}}) + '\n```'
    return {'body': body, 'url': 'https://x/issues/7#issuecomment-55'}


def design(sent=(), done=False):
    return {'dispatch': 'ctx_aaaaaaaaaaaa', 'run': 'run_0123456789ab', 'machine': 'local', 'role': 'grill', 'step': 'grill',
            'sent': list(sent), 'done': done}


class Factory(Dispatch):
    repo = SF

    def setUp(self):
        super().setUp()
        data = yaml.safe_load(self.config.read_text())
        data['repos'] = [self.repo]
        self.config.write_text(yaml.safe_dump(data))

    def decided(self, decision='small'):
        """'small': the reviewer approved the head (ADR 0046); 'big': no review at the head yet."""
        self.verdict = 'APPROVED' if decision == 'small' else None

    def seed(self, *issues, prs=None):
        super().seed(*issues, prs=prs)
        if getattr(self, 'verdict', None):
            self.reviewed('12', verdict=self.verdict)

    def gate_issue(self, artifacts=None):
        return issue(step='merge-gate', labels=['approved:grill', 'approved:prototype'], comments=[block([], {'pr': '12', **(artifacts or {})})])

    def opened(self, done):
        return [a for a in self.actions(done) if a['action'] == 'gate-open']


class SoftwareFactoryWork(Factory):
    def test_a_verified_head_with_green_checks_merges_with_no_owner_page(self):
        self.decided('small')
        self.seed(self.gate_issue(), prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF, 'checks': [{'conclusion': 'SUCCESS'}]}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.opened(done), [])
        self.assertEqual([a['action'] for a in self.actions(done)], ['self-approve', 'merge'], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', SF, '--merge']])
        self.assertIn('approved:merge', self.labels())
        self.assertTrue(self.db()['issues'][0].get('closed'))
        answer = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('Approved merge')]
        self.assertIn(HEAD, answer[0])

    def test_a_red_check_stops_the_merge_and_opens_no_page(self):
        self.decided('small')
        self.seed(self.gate_issue(), prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF, 'checks': [{'conclusion': 'FAILURE'}]}})
        done = self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertEqual(self.opened(done), [])
        self.assertNotIn('approved:merge', self.labels())

    def test_a_head_nobody_reviewed_waits_for_its_review_and_opens_no_page(self):
        self.decided('big')
        self.seed(self.gate_issue(), prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF}})
        done = self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertEqual(self.opened(done), [])

    def test_a_head_that_moved_after_the_auto_approval_does_not_merge_unverified(self):
        self.decided('big')
        self.seed(issue(step='merge-gate', labels=['approved:grill', 'approved:prototype', 'approved:merge'],
                        comments=[block([], {'pr': '12', 'self-merge-head': 'c' * 40})]),
                  prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF}})
        self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])

    def test_the_grill_opens_no_page_and_the_session_answers_its_own_questions_once(self):
        self.seed(issue(step='grill', comments=[block([design()], {'grill-page': URL})]))
        done = self.run_cli('tick')
        self.assertEqual(self.opened(done), [])
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        body = next(c for c in self.calls('orca', 'orchestration', 'send'))
        sent = Path(body[body.index('--body-file') + 1]).read_text()
        self.assertIn('answer every question yourself', sent)
        self.assertIn('--by agent', sent)

    def test_a_design_session_that_reported_done_has_its_grill_and_prototype_passed(self):
        self.seed(issue(step='grill', comments=[block([design(done=True)])]))
        done = self.run_cli('tick')
        self.assertEqual(self.opened(done), [])
        self.assertTrue({'approved:grill', 'approved:prototype'} <= self.labels(), done.stderr)

    def test_build_worker_done_needs_no_review_page(self):
        self.decided('small')
        self.seed(issue(step='build', labels=['approved:grill', 'approved:prototype'], comments=[block([
            {'dispatch': 'ctx_bbbbbbbbbbbb', 'run': 'run_0123456789ab', 'machine': 'local', 'role': 'build', 'step': 'build'}])]),
            prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF}})
        db = self.db()
        db['prs']['12']['body'] = 'No test: UI copy\n'
        self.state_file.write_text(json.dumps(db))
        repo = self.root / 'evidence-repo'
        repo.mkdir()
        import subprocess
        subprocess.run(['git', '-C', str(repo), 'init', '-q', '-b', 'main'], check=True)
        ev = self.run_cli('test-evidence', f'{SF}#7', '--pr', '12', '--repo-dir', str(repo), '--base', 'HEAD', '--out', str(self.root / 'ev'))
        self.assertEqual(ev.returncode, 0, ev.stderr)
        done = self.run_cli('worker-done', f'{SF}#7', '--role', 'build', '--pr', '12')
        self.assertEqual(done.returncode, 0, done.stderr)
        tick = self.run_cli('tick')         # build -> verify (the reviewer approved) -> merge-gate -> merged, no page in between
        self.assertEqual(self.opened(tick), [], tick.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', SF, '--merge']], tick.stdout + tick.stderr)


class ProductRepo(Factory):
    repo = REPO

    def test_a_product_repo_still_stops_at_its_owner_page(self):
        self.decided('small')
        self.seed(issue(step='merge-gate', labels=['approved:grill'], comments=[block([], {'pr': '12', 'review-page': '/tmp/page'})]),
                  prs={'12': {'head': HEAD, 'files': ['a.py'], 'diff': DIFF}})
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])

    def test_a_product_grill_still_opens_its_page(self):
        self.seed(issue(step='grill', comments=[block([design()], {'grill-page': URL})]))
        done = self.run_cli('tick')
        self.assertEqual([(a['action'], a.get('gate')) for a in self.actions(done)], [('gate-open', 'grill')], done.stderr)


if __name__ == '__main__':
    unittest.main()
