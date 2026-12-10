"""The owner's requests are issues (owner, 9 Dec 2026: "I believe if any requests were to made into an issue list, it wouldn't be
forgotten in the context"). dispatcher/requests.py: an open owner-request issue whose worker was lost gets one fresh worker, a worker
that reported with the issue still open is told to close it, and after RESTARTS the issue stays open with one comment."""

import json
import os
import unittest
from unittest import mock
from pathlib import Path

from dispatcher import requests
from dispatcher.workers import Status

NOW = 1_800_000_000.0


def st(**kw):
    base = dict(live=False, stage='input_accepted', run=None, terminal=None, finished_at=None, context_tokens=None, state='ready',
                liveness='exited', progress_at=NOW - 3600)
    base.update(kw)
    return Status(**base)


def issue(n=5, comments=(), body=None):
    return {'number': n, 'title': 'Request: fix x', 'labels': [{'name': requests.LABEL}],
            'body': body if body is not None else requests.issue_body('also regarding the $1 thing in carehub:\nfind what we left out'),
            'comments': [{'body': c} for c in comments]}


class CheckAll(unittest.TestCase):
    full, machine = False, 'local'

    def run_check(self, issues, status):
        self.started, self.told, self.said = [], [], []

        def restart(req, why):
            self.started.append((req.id, why, requests.brief(req, why)))
            return None if self.full else ('ctx_00000000new1', self.machine)
        out = requests.check_all([('o/r', i) for i in issues], lambda req: status, restart, self.told.append,
                             lambda req, text: self.said.append(text), now=NOW)
        return out

    def test_a_lost_worker_is_restarted_once_with_the_owners_words_and_the_old_worktree(self):
        out = self.run_check([issue(comments=[requests.marker('ctx_aaaaaaaaa001')])], st())
        self.assertEqual([o['action'] for o in out], ['restart'])
        brief = self.started[0][2]
        self.assertIn('also regarding the $1 thing in carehub:\nfind what we left out', brief)     # his words, $1 kept literally
        self.assertIn('worker-show --dispatch ctx_aaaaaaaaa001', brief)
        self.assertIn('gh issue close 5 -R o/r', brief)
        self.assertIn(requests.marker('ctx_00000000new1'), self.said[0])      # the next tick reads the new worker

    def test_a_restart_elsewhere_is_marked_with_its_machine_and_no_room_waits(self):
        self.machine = 'my-pc'
        self.run_check([issue(comments=[requests.marker('ctx_aaaaaaaaa001')])], st())
        self.assertIn(requests.marker('ctx_00000000new1', 'my-pc'), self.said[0])      # the next tick asks my-pc about it
        self.full = True
        out = self.run_check([issue(comments=[requests.marker('ctx_aaaaaaaaa001')])], st())
        self.assertEqual((out[0]['action'], self.said), ('held', []))                  # no machine has room: nothing said, next tick

    def test_the_brief_asks_for_a_draft_pr_and_a_restart_continues_it(self):
        req = requests.Request('o/r', issue())
        self.assertIn('draft PR whose body has the line `Request: o/r#5`', requests.brief(req))
        again = requests.brief(req, 'lost', {'number': 12, 'branch': 'me/req-5'})
        self.assertIn('git push origin HEAD:me/req-5', again)
        self.assertNotIn('open a draft PR', again)

    def test_running_unknown_and_fresh_notes_are_left_alone(self):
        for s in (st(live=True, liveness='live'), st(liveness='unverifiable'), st(progress_at=NOW - 60), None):
            with self.subTest(s=s):
                out = self.run_check([issue(comments=[requests.marker('ctx_aaaaaaaaa001')])], s)
                self.assertEqual((self.started, self.said), ([], []))
                self.assertEqual(out[0]['action'], 'none')

    def test_a_reported_worker_with_the_issue_open_is_told_once(self):
        c = [requests.marker('ctx_aaaaaaaaa001')]
        self.run_check([issue(comments=c)], st(state='succeeded'))
        self.assertEqual(len(self.told), 1)
        out = self.run_check([issue(comments=c + self.said)], st(state='succeeded'))
        self.assertEqual((self.told, out[0]['action']), ([], 'none'))

    def test_one_requests_error_is_its_own_row_and_the_next_request_is_still_restarted(self):
        # 9 Dec 2026, loop.log: a fenced tell to sf#970's worker raised out of the pass every tick, so no request after it was checked
        def tell(req):
            raise RuntimeError('consumer_fenced: send needs the coordinator bound to the Run')
        told = issue(n=5, comments=[requests.marker('ctx_aaaaaaaaa001')])
        lost = issue(n=6, comments=[requests.marker('ctx_aaaaaaaaa002')])
        said = []
        out = requests.check_all([('o/r', told), ('o/r', lost)],
                                 lambda req: st(state='succeeded') if req.number == 5 else st(state='failed'),
                                 lambda req, why: ('ctx_00000000new2', 'local'), tell, lambda req, text: said.append((req.number, text)), now=NOW)
        self.assertEqual([(o['request'], o['action']) for o in out], [('o/r#5', 'error'), ('o/r#6', 'restart')])
        self.assertIn('consumer_fenced', out[0]['why'])
        self.assertEqual([n for n, _ in said], [6])       # #5 is not marked told, so the next tick tells it again

    def test_after_the_restarts_it_stays_open_with_one_comment(self):
        c = [requests.marker(f'ctx_aaaaaaaaa00{i}') for i in range(requests.RESTARTS + 1)]
        out = self.run_check([issue(comments=c)], st(state='failed'))
        self.assertEqual((out[0]['action'], self.started), ('give-up', []))
        out = self.run_check([issue(comments=c + self.said)], st(state='failed'))
        self.assertEqual((out[0]['action'], self.said), ('none', []))

    def test_no_marker_yet_starts_nothing_and_other_issues_are_ignored(self):
        other = {'number': 9, 'title': 'x', 'labels': [], 'body': '', 'comments': []}
        out = self.run_check([issue(), other], None)
        self.assertEqual([(o['request'], o['action']) for o in out], [('o/r#5', 'none')])
        self.assertEqual(self.started, [])

    def test_the_words_round_trip_through_the_issue_body(self):
        for words in ('x', 'two\nlines', 'quotes "a" and $1 and `b`', '  > nested quote'):
            with self.subTest(words=words):
                self.assertEqual(requests.words_of(requests.issue_body(words)), words.strip())


from tests.test_dispatch_tracer import Dispatch, REPO      # noqa: E402


class GodWork(Dispatch):
    """`god work` = `dispatch request`, driven with the fake gh and Orca: the issue first, then the worker, then its marker; a later tick
    restarts the worker when Orca says its process exited with no report."""

    OUTSIDE_ORCA = {k: v for k, v in os.environ.items() if k not in ('ORCA_AGENT_SESSION_ID', 'ORCA_TERMINAL_HANDLE')}

    @mock.patch.dict(os.environ, OUTSIDE_ORCA, clear=True)
    def test_a_request_is_an_issue_with_its_worker_and_a_lost_worker_is_restarted_by_the_tick(self):
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}}}))
        words = 'also regarding the $1 thing in carehub: find what we left out'
        done = self.run_cli('request', words, '--repo', REPO)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(done.stdout.strip().splitlines()[-1])
        issue = self.db()['issues'][0]
        self.assertEqual([l['name'] for l in issue['labels']], [requests.LABEL])
        self.assertIn('> ' + words, issue['body'])
        self.assertIn(requests.marker(got['dispatchId']), issue['comments'][-1]['body'])
        brief = Path(self.starts()[0][self.starts()[0].index('--spec-file') + 1]).read_text()
        self.assertIn(f'gh issue close 1 -R {REPO}', brief)
        self.assertEqual(self.starts()[0][self.starts()[0].index('--from') + 1], 'bot:GOD')    # outside Orca: its report reaches GOD's chat

        self.worker(got['dispatchId'], liveness='exited', state='ready', progressUpdatedAt='2026-12-08T07:03:53.063Z')
        tick = self.run_cli('tick')
        self.assertEqual(tick.returncode, 0, tick.stderr)
        self.assertEqual(len(self.starts()), 2, tick.stdout)
        self.assertIn('request-restart', tick.stdout)
        again = self.run_cli('tick')       # the new worker is live: nothing more
        self.assertEqual(len(self.starts()), 2, again.stdout)
        for start in self.starts():        # owner, 10 Dec 2026: a request's worker, and its restart, is Sonnet at high effort
            self.assertEqual(start[start.index('--model') + 1], 'anthropic/claude-sonnet-5-5')
            self.assertEqual(start[start.index('--effort') + 1], 'high')

    def test_a_restart_the_tick_makes_is_not_lost_to_the_dispatcher_runs_fence(self):
        # 9 Dec 2026, loop.log: every restart of sf#963 and sf#969 failed with consumer_fenced, so the lost workers stayed lost
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}}}))
        got = json.loads(self.run_cli('request', 'check for all red sessions', '--repo', REPO).stdout.strip().splitlines()[-1])
        self.worker(got['dispatchId'], liveness='exited', state='failed')
        db = self.db()
        db['orca']['fail'] = {'worker-start': ['consumer_fenced: worker-start needs the coordinator bound to the Run']}
        self.state_file.write_text(json.dumps(db))
        tick = self.run_cli('tick')
        self.assertIn('request-restart', tick.stdout, tick.stderr)
        self.assertNotIn('owner requests: OrcaError', tick.stderr)
        start = self.starts()[-1]
        bound = [c for c in self.calls('orca') if c[2] == 'run-use']
        self.assertEqual(bound[-1][bound[-1].index('--id') + 1], start[start.index('--run') + 1])

    def test_a_restart_starts_from_the_requests_draft_pr_branch(self):
        # ADR 0046 (9 Dec 2026): the durable pipeline: a lost worker's successor continues its pushed commits, not a fresh branch
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}},
                                               'all_prs': [{'number': 31, 'headRefName': 'me/req-1', 'body': f'Fix it\n\nRequest: {REPO}#1'},
                                                           {'number': 32, 'headRefName': 'other', 'body': f'Request: {REPO}#11'}]}))
        got = json.loads(self.run_cli('request', 'fix the thing', '--repo', REPO).stdout.strip().splitlines()[-1])
        self.assertNotIn('--base-branch', self.starts()[0])
        # its folder is gone (a sweep removed it), so the successor gets one worktree on the PR's own branch, as a retry of its Task
        self.worker(got['dispatchId'], liveness='exited', state='failed', workspace=f'repo-1::{self.root}/gone/req-1')
        tick = self.run_cli('tick')
        self.assertIn('request-restart', tick.stdout, tick.stderr)
        made = self.calls('orca', 'worktree', 'create')
        self.assertEqual(len(made), 1)
        self.assertEqual(made[0][made[0].index('--branch') + 1], 'me/req-1')
        self.assertEqual(made[0][made[0].index('--base-branch') + 1], 'origin/me/req-1')
        second = self.starts()[1]
        self.assertEqual(second[second.index('--retry-of') + 1], got['dispatchId'])
        brief = self.sent_brief()
        self.assertIn('You continue draft PR #31', brief)
        self.assertIn('git push origin HEAD:me/req-1', brief)

    def sent_brief(self):
        send = [c for c in self.calls('orca', 'orchestration', 'send') if '--body-file' in c][-1]
        return Path(send[send.index('--body-file') + 1]).read_text()

    def test_a_lost_request_worker_is_retried_in_its_own_workspace(self):
        # owner, 9 Dec 2026: one worker per task, in one workspace; Orca's retry keeps the Task (its lock) and the folder
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}}}))
        got = json.loads(self.run_cli('request', 'fix the thing', '--repo', REPO).stdout.strip().splitlines()[-1])
        self.worker(got['dispatchId'], liveness='exited', state='ready', progressUpdatedAt='2026-12-08T07:03:53.063Z')
        tick = self.run_cli('tick')
        self.assertIn('request-restart', tick.stdout, tick.stderr)
        second = self.starts()[1]
        self.assertEqual(second[second.index('--retry-of') + 1], got['dispatchId'])
        self.assertNotIn('--name', second)
        self.assertEqual(self.calls('orca', 'worktree', 'create'), [])
        self.assertIn(['orca', 'orchestration', 'worker-stop', '--dispatch', got['dispatchId']],
                      [c[:5] for c in self.calls('orca', 'orchestration', 'worker-stop')])     # the open Dispatch settled first
        self.assertIn('fix the thing', self.sent_brief())

    @mock.patch.dict(os.environ, {'ORCA_AGENT_SESSION_ID': 'loop-terminal', 'ORCA_TERMINAL_HANDLE': 'term_loop'})
    def test_from_inside_an_orca_terminal_the_bind_and_the_restart_act_as_one_caller(self):
        # 9 Dec 2026, loop.log after #976: the loop runs in an Orca terminal, so its run-use bound that session while the start said
        # --from bot:GOD, another caller, and was fenced again (sf#969 on my-pc)
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}}}))
        got = json.loads(self.run_cli('request', 'check for all red sessions', '--repo', REPO).stdout.strip().splitlines()[-1])
        self.worker(got['dispatchId'], liveness='exited', state='failed')
        db = self.db()
        db['orca']['fail'] = {'worker-start': ['consumer_fenced: worker-start needs the coordinator bound to the Run']}
        self.state_file.write_text(json.dumps(db))
        self.assertIn('request-restart', self.run_cli('tick').stdout)
        binds = [c for c in self.calls('orca') if c[2] == 'run-use']
        self.assertTrue(binds)
        for call in [*binds, *self.starts()]:
            self.assertNotIn('--from', call)


class Tell(Dispatch):
    """A request worker that reported with its issue open is told through its own Run, on its own machine."""

    def test_a_reported_worker_on_another_machine_is_told_through_its_run_never_send_environment(self):
        # 9 Dec 2026, loop.log: 'orca orchestration send --environment my-pc --to dispatch:ctx_ae8e378e2d29 ... consumer_fenced' every tick
        self.seed()
        self.state_file.write_text(json.dumps({**self.db(), 'orca': {'bound': {}, 'screens': {}, 'workers': {}}}))
        got = json.loads(self.run_cli('request', 'proof run', '--repo', REPO).stdout.strip().splitlines()[-1])
        db = self.db()
        db['issues'][0]['comments'][-1]['body'] = requests.marker(got['dispatchId'], 'my-pc') + ' Worker is on it.'
        db['orca']['workers'][got['dispatchId']].update(state='succeeded', runId='run_mypcworker1')
        self.state_file.write_text(json.dumps(db))
        tick = self.run_cli('tick')
        self.assertIn('request-tell', tick.stdout, tick.stderr)
        self.assertNotIn('owner requests:', tick.stderr)
        send = [c for c in self.calls('orca') if c[2] == 'send' and f'dispatch:{got["dispatchId"]}' in c][-1]
        self.assertNotIn('--environment', send)
        self.assertEqual((send[send.index('--on') + 1], send[send.index('--run') + 1]), ('my-pc', 'run_mypcworker1'))
        self.assertIn(requests.TOLD, self.db()['issues'][0]['comments'][-1]['body'])


if __name__ == '__main__':
    unittest.main()
