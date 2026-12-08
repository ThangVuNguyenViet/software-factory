"""sf#868 (owner, 8 Dec 2026: "for any software factory work: auto merge & auto approve grill based on recommendations"). A repo listed
under `auto_gates` in dispatcher.yaml (the factory's own) gets no grill page and no merge page: its design session answers each question
on its recommendation and approves the spec itself, and its PR merges after the pre-merge conflict check and the PR's checks, with no
owner page. Every other repo keeps both owner gates (tests/test_dispatch_grill.py, tests/test_dispatch_merge.py)."""

import json
import sys
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
from dispatcher import askpage  # noqa: E402
from test_dispatch_merge import block, issue, pr, worker  # noqa: E402
from test_dispatch_tracer import REPO, Dispatch  # noqa: E402

URL = 'http://localhost:4317/?t=abc'


class AutoGates(Dispatch):
    def setUp(self):
        super().setUp()
        data = yaml.safe_load(self.config.read_text())
        data['auto_gates'] = [REPO]
        self.config.write_text(yaml.safe_dump(data))

    def waiting(self):
        path = askpage.waiting_file(self.home)
        return [i['url'] for i in json.loads(path.read_text())['items']] if path.exists() else []

    def sent_bodies(self):
        return [Path(c[c.index('--body-file') + 1]).read_text() for c in self.calls('orca', 'orchestration', 'send')]


class Grill(AutoGates):
    def test_a_grill_page_already_up_never_opens_for_the_owner_and_the_session_is_told_once_to_finish_it(self):
        # the factory grills in flight on 8 Dec 2026 (sf#838, #819, #804, ...) waited on the owner's page: each session is told once
        self.seed(issue(comments=[block([worker('grill', 'grill')])]))
        ready = self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())
        self.assertEqual(ready.returncode, 0, ready.stderr)
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['resume-worker'], done.stderr)
        self.assertNotIn('gate-open', [a['action'] for a in self.actions(ready)])
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.calls('open'), [])
        [body] = self.sent_bodies()
        self.assertIn('recommended option', body)
        self.assertIn(f'bin/dispatch approve {REPO}#7 grill', body)
        again = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(again)], ['wait'], again.stderr)
        self.assertEqual(len(self.sent_bodies()), 1)
        self.assertEqual(self.waiting(), [])

    def test_the_sessions_own_approval_moves_the_task_to_build(self):
        self.seed(issue(comments=[block([worker('grill', 'grill')])]))
        done = self.run_cli('approve', f'{REPO}#7', 'grill', '--answer', 'Approve spec', '--by', 'auto', '--session', self.grill_session())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('approved:grill', self.labels())
        self.run_cli('tick')
        self.assertIn('step:build', self.labels())

    def test_another_repo_still_opens_the_grill_page(self):
        data = yaml.safe_load(self.config.read_text())
        data['auto_gates'] = ['someone/else']
        self.config.write_text(yaml.safe_dump(data))
        self.seed(issue(comments=[block([worker('grill', 'grill')])]))
        self.run_cli('grill-ready', f'{REPO}#7', '--url', URL, '--session', self.grill_session())
        done = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(done)], ['gate-open'], done.stderr)
        self.assertEqual(self.waiting(), [URL])


class Merge(AutoGates):
    def gate_issue(self):
        return issue(step='merge-gate', labels=['approved:grill'], comments=[block([], {'pr': '12', 'review-page': '/tmp/page'})])

    def test_the_pr_merges_with_no_owner_page_once_its_checks_are_green(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [{'conclusion': 'SUCCESS'}]}})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([a['action'] for a in self.actions(done)], ['auto-merge', 'merge'], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertEqual(self.labels(), {'step:done', 'approved:grill', 'approved:merge'})
        self.assertEqual(self.waiting(), [])
        self.assertEqual(self.calls('open'), [])
        answer = [c['body'] for c in self.db()['issues'][0]['comments'] if c['body'].startswith('Approved merge')]
        self.assertEqual(len(answer), 1)
        self.assertIn('owner, 8 Dec 2026', answer[0])

    def test_a_pending_or_failed_check_holds_the_merge_and_opens_no_page(self):
        for state in ({'status': 'IN_PROGRESS'}, {'conclusion': 'FAILURE'}):
            self.seed(self.gate_issue(), prs={'12': {**pr(), 'checks': [state]}})
            done = self.run_cli('tick')
            self.assertEqual([a['action'] for a in self.actions(done)], ['wait'], done.stderr)
            self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
            self.assertNotIn('approved:merge', self.labels())
            self.assertEqual(self.waiting(), [])

    def test_a_conflict_still_goes_back_to_build_before_any_merge(self):
        self.seed(self.gate_issue(), prs={'12': {**pr(), 'mergeable': 'CONFLICTING'}})
        done = self.run_cli('tick')
        self.assertIn('merge-conflict', [a['action'] for a in self.actions(done)], done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertIn('step:build', self.labels())


if __name__ == '__main__':
    unittest.main()
