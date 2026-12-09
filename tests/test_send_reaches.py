"""Every Send on an owner page reaches someone, and clears Needs you (owner, 8 Dec 2026: "sending should mean either sending as message to
the worker, or to the GOD's linked worker inbox, so it could clear the Need me in Orca as well"). A review comment, a Send back and an ask
page's comment or answer go to the worker as an Orca message in the click's own request; with no live worker, or a send Orca refuses, on
the issue, which the next worker answers first (owner, 9 Dec 2026). The page says where they went and waits on the worker or the issue,
not on the owner, until a reply or a new question."""
import json
import unittest
from pathlib import Path
from types import SimpleNamespace

from dispatcher import askgrill, askpage, minute, reviewsession
from tests.test_dispatch_merge import HEAD1, block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, Dispatch
from tests.test_page_clicks import save_click

COMMENT = {'q': 'q1', 'type': 'thread', 'text': '[hunk a.py] why a pin?'}


class Page(Dispatch):
    def gate(self, workers=True):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review of the PR</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')] if workers else [], {'pr': '12', 'review-page': str(page)})]),
                  prs={'12': pr()})
        self.session = reviewsession.create(self.home, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}),
                                            page, HEAD1)
        reviewsession.set_hook(self.session, ['dispatch'], {'kind': 'review', 'task': f'{REPO}#7', 'head': HEAD1})
        askpage.write_waiting(self.home, [{'key': f'merge:{REPO}#7', 'task': f'{REPO}#7', 'title': 'Add the thing', 'url': 'http://x/',
                                           'what': 'review and merge'}])

    def click(self, seq, *actions):
        save_click(self.session, seq, *actions)
        done = self.run_cli('page-event', str(self.session))
        self.assertEqual(done.returncode, 0, done.stderr)

    def sends(self, to):
        return [c for c in self.calls('orca', 'orchestration', 'send') if c[c.index('--to') + 1] == to]

    def thread(self):
        return [(m['who'], m['text']) for m in reviewsession.thread_load(self.home / 'review-threads' / f'{REPO.replace("/", "__")}-7.json')]

    def sent(self):
        return {i['key']: i['sent'] for i in askpage.waiting(self.home)['items']}

    def fail_sends(self, n=1):
        db = self.db()
        db.setdefault('orca', {'bound': {}, 'workers': {}, 'screens': {}}).setdefault('fail', {})['send'] = ['worker_not_found: gone'] * n
        self.state_file.write_text(json.dumps(db))


class Review(Page):
    def test_a_comment_reaches_the_live_worker_and_the_page_waits_on_it(self):
        self.gate()
        self.click(1, COMMENT)
        self.assertEqual(len(self.sends('dispatch:ctx_aaaaaaaaaaaa')), 1)
        self.assertEqual(self.sends('bot:GOD'), [])
        self.assertEqual(self.thread(), [('owner', 'why a pin?'), ('dispatcher', askpage.SENT_TO_WORKER)])
        self.assertEqual(self.sent(), {f'merge:{REPO}#7': 'the worker'})
        self.assertEqual(minute.pages(self.home), [])                         # out of Needs you
        done = self.run_cli('review-reply', f'{REPO}#7', '--to', '1', '--text', 'because')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.sent(), {f'merge:{REPO}#7': ''})              # the reply puts it back
        self.assertEqual([p['key'] for p in minute.pages(self.home)], [f'merge:{REPO}#7'])

    def on_issue(self, words):
        return [c['body'] for c in self.db()['issues'][0]['comments'] if words in c['body'] and c['body'].startswith(askpage.NEXT_WORKER_FIRST)]

    def test_a_comment_whose_worker_send_fails_goes_on_the_issue(self):
        self.gate()
        self.fail_sends()
        self.click(1, COMMENT)
        self.assertEqual(self.sends('bot:GOD'), [])
        self.assertEqual(len(self.on_issue('why a pin?')), 1)
        self.assertEqual(self.thread(), [('owner', 'why a pin?'), ('dispatcher', askpage.ON_THE_ISSUE)])
        self.assertEqual(self.sent(), {f'merge:{REPO}#7': 'the issue'})
        state = reviewsession.read_state(self.session)['questions'][0]['thread']
        self.assertNotIn('Not sent', json.dumps(state))

    def test_a_comment_with_no_worker_goes_on_the_issue_and_its_needs_you_closes_with_where_it_went(self):
        self.gate(workers=False)
        self.click(1, COMMENT)
        self.assertEqual(len(self.on_issue('why a pin?')), 1)
        page = f'http://localhost:8765/w/{REPO.replace("#", "/")}/7/merge/'
        item = {'number': 44, 'status': 'needs_you', 'title': 'x', 'links': [{'kind': 'url', 'ref': page}]}
        ops = minute.plan([item], minute.pages(self.home), {}, minute.sent(self.home))
        self.assertEqual([(o['op'], o['item'], o.get('note')) for o in ops], [('close', '44', 'Sent on the page; waiting on the issue.')])

    def test_send_back_with_no_worker_and_no_note_still_goes(self):
        self.gate(workers=False)
        self.click(1, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'B'})
        self.assertEqual(len(self.on_issue('ask him what to change')), 1)
        self.assertIn('step:build', self.labels())
        self.assertEqual(reviewsession.read_state(self.session)['questions'][0]['status'], 'answered')


class Ask(Page):
    def ask(self, fail=False):
        self.seed(issue(step='build', labels=['approved:grill'], comments=[block([worker('build', 'build')])]))
        ask = askpage.create(self.home, f'ask:{REPO}#7:1', 'ask', 'Which export format?', askpage.options_of(['CSV | plain', 'XLSX | rich']),
                             task=f'{REPO}#7', title='Add the thing', extra={'ask_id': '1', 'worker': 'ctx_aaaaaaaaaaaa'})
        self.session = askgrill.create(self.home, ask)
        reviewsession.set_hook(self.session, ['dispatch'], {'kind': 'ask', 'ask': ask['id']})
        if fail:
            self.fail_sends()
        return ask

    def ask_thread(self):
        return [(m['who'], m['text']) for m in reviewsession.thread_load(self.session / 'thread.json')]

    def test_a_comment_on_an_ask_page_reaches_the_worker_and_the_ask_waits_on_it(self):
        ask = self.ask()
        self.click(1, {'q': 'q1', 'type': 'thread', 'text': 'what does XLSX cost us?'})
        sent = self.sends('dispatch:ctx_aaaaaaaaaaaa')
        self.assertEqual(len(sent), 1)
        self.assertIn('what does XLSX cost us?', Path(sent[0][sent[0].index('--body-file') + 1]).read_text())
        self.assertEqual(self.ask_thread(), [('owner', 'what does XLSX cost us?'), ('dispatcher', askpage.SENT_TO_WORKER)])
        self.assertEqual(self.sent()[ask['id']], 'the worker')

    def test_an_ask_answer_whose_worker_is_gone_goes_on_the_issue(self):
        ask = self.ask(fail=True)
        self.click(1, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'A'})
        self.assertEqual(self.sends('bot:GOD'), [])
        self.assertTrue([c for c in self.db()['issues'][0]['comments'] if c['body'].startswith(askpage.NEXT_WORKER_FIRST) and 'CSV' in c['body']])
        self.assertTrue(askpage.load(self.home, ask['id'])['answered'])
        self.assertEqual(self.ask_thread()[-1], ('dispatcher', askpage.ON_THE_ISSUE))


class OutsideOrca(unittest.TestCase):
    """The root cause of "Not sent": a page server runs outside an Orca terminal, where Orca refuses run-use (stable_pane_required) and
    takes the send itself with --run. The refused bind is skipped, never the send."""
    def test_a_bind_refused_for_want_of_a_terminal_still_sends_with_its_run(self):
        from unittest import mock
        from dispatcher import ledger, workers
        calls = []

        def orca(cmd, machine='local'):
            calls.append(cmd[:2])
            if cmd[1] == 'run-use':
                raise workers.OrcaError('orca orchestration run-use --id run_1 --from bot:GOD: error: stable_pane_required: no stable pane')
            return 'ok'
        ref = ledger.WorkerRef(dispatch='ctx_aaaaaaaaaaaa', run='run_1', machine='local', role='build', step='build')
        body = Path(self.id().replace('.', '_'))
        with mock.patch.object(workers, '_orca', orca), mock.patch.object(workers, '_wake', lambda *a, **k: None):
            self.assertIsNone(workers.send(ref, 'Review comment', body, task_id='a/b#7'))
        self.assertEqual(calls, [['orchestration', 'run-use'], ['orchestration', 'send']])


class GrillSession(unittest.TestCase):
    """A grill page with no handler: a Send past agent.handled waits on the worker, or on GOD when the server forwarded it there."""
    def test_sent_to_reads_the_sessions_events_and_where_the_server_forwarded(self):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        session = Path(tmp.name)
        (session / 'state.json').write_text(json.dumps({'agent': {'handled': 1}, 'questions': []}))
        save_click(session, 1, COMMENT)
        self.assertEqual(askpage.sent_to(session), '')
        save_click(session, 2, COMMENT)
        self.assertEqual(askpage.sent_to(session), 'the worker')
        (session / 'forwarded.json').write_text(json.dumps({'seq': 2, 'to': 'GOD'}))
        self.assertEqual(askpage.sent_to(session), 'GOD')
        (session / 'state.json').write_text(json.dumps({'agent': {'handled': 2}, 'questions': []}))     # the agent took it
        self.assertEqual(askpage.sent_to(session), '')


if __name__ == '__main__':
    unittest.main()
