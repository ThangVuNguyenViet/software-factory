"""#553, #610, #717: the merge decision is a grill-with-ui session in review mode (ADR 0021). A click on the page is an event in the session's
events.jsonl; the page server's on-send hook and the tick (plain code, no model call) record the owner's answer, and Merge goes through the dispatcher's
own merge at the head the page was built for."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from dispatcher import ledger, reviewsession, steps
from tests.test_dispatch_merge import HEAD1, HEAD2, block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, ROOT, Dispatch


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


class Session(unittest.TestCase):
    """The click handler against a fake events file: no server, no model."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.page = self.dir / 'page'
        self.page.mkdir()
        (self.page / 'index.html').write_text('<html><body>review</body></html>')
        self.task = SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'})
        self.session = reviewsession.create(self.dir, self.task, self.page, HEAD1)
        self.thread = self.dir / 'thread.json'
        self.answers, self.comments = [], []
        self.reply = {'ok': True, 'message': 'Merging.'}
        self.send_ok = True

    def on_answer(self, choice, note):
        self.answers.append((choice, note))
        return self.reply

    def on_comment(self, anchor, text):
        self.comments.append((anchor, text))
        if self.send_ok:
            reviewsession.thread_add(self.thread, 'owner', text, anchor)
            return {'ok': True}
        return {'ok': False, 'error': 'No worker to send this to.'}

    def event(self, seq, *actions):
        with (self.session / 'events.jsonl').open('a') as f:
            f.write(json.dumps({'type': 'send', 'seq': seq, 'at': 'now', 'session': str(self.session), 'actions': list(actions)}) + '\n')

    def handle(self, seq):
        ev = next(e for e in reviewsession.events(self.session) if e['seq'] == seq)
        return reviewsession.handle(self.session, ev, self.thread, self.on_answer, self.on_comment)

    def q1(self):
        return reviewsession.read_state(self.session)['questions'][0]

    def test_the_session_is_a_review_with_one_decision_and_pick_if_on_the_others(self):
        st = reviewsession.read_state(self.session)
        self.assertEqual(st['review']['version'], HEAD1[:8])
        self.assertTrue((self.session / 'review' / 'index.html').is_file())      # the page folder, linked
        q = st['questions'][0]
        self.assertEqual(q['title'], 'Merge PR #12?')
        self.assertEqual([(o['k'], 'pickIf' in o) for o in q['options']], [('A', False), ('B', True), ('C', True)])
        self.assertEqual(q['rec']['option'], 'A')

    def test_an_existing_session_is_kept(self):
        self.event(1, {'q': 'q1', 'type': 'thread', 'text': 'hi'})
        self.handle(1)
        again = reviewsession.create(self.dir, self.task, self.page, HEAD1)
        self.assertEqual(again, self.session)
        self.assertEqual(len(self.q1()['thread']), 1)

    def test_a_new_head_is_a_new_session(self):
        self.assertNotEqual(reviewsession.create(self.dir, self.task, self.page, HEAD2), self.session)

    def test_merge_is_answered_once_at_the_head_and_the_page_is_locked(self):
        self.event(1, {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'})
        self.assertTrue(self.handle(1))
        self.assertEqual(self.answers, [('merge', '')])
        st = reviewsession.read_state(self.session)
        self.assertEqual(st['questions'][0]['status'], 'answered')
        self.assertEqual(st['finished']['note'], 'Merging.')
        self.assertEqual(st['agent']['handled'], 1)
        self.assertEqual(st['questions'][0]['thread'][-1], {'who': 'agent', 'text': 'Merging.', 'at': st['questions'][0]['thread'][-1]['at']})

    def test_a_comment_goes_to_the_worker_with_its_anchor_and_shows_in_the_thread(self):
        self.event(1, {'q': 'q1', 'type': 'thread', 'text': '[graph 1 node pin] why a pin?'})
        self.assertFalse(self.handle(1))
        self.assertEqual(self.comments, [('graph 1 node pin', 'why a pin?')])
        self.assertEqual(self.answers, [])
        self.assertEqual(self.q1()['status'], 'open')
        self.assertEqual([m['text'] for m in self.q1()['thread']], ['[graph 1 node pin] why a pin?'])
        self.assertEqual(self.q1()['thread'][0]['who'], 'user')

    def test_a_comment_that_could_not_be_sent_says_so_in_the_thread(self):
        self.send_ok = False
        self.event(1, {'q': 'q1', 'type': 'thread', 'text': 'hello'})
        self.handle(1)
        self.assertEqual([(m['who'], m['text']) for m in self.q1()['thread']], [('agent', 'Not sent: No worker to send this to.')])

    def test_send_back_with_comments_in_the_same_event_sends_them_once_as_the_note(self):
        self.event(1, {'q': 'q1', 'type': 'thread', 'text': 'rename it'}, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'B'})
        self.reply = {'ok': True, 'message': 'Sent back.'}
        self.assertTrue(self.handle(1))
        self.assertEqual(self.comments, [])                      # Send back carries the comments itself
        self.assertEqual(self.answers, [('send-back', '')])
        self.assertEqual(reviewsession.thread_load(self.thread)[0]['text'], 'rename it')

    def test_a_refused_answer_leaves_the_question_open_and_says_why(self):
        self.reply = {'ok': False, 'error': 'The PR has a new commit since this page was built.'}
        self.event(1, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'A'})
        self.assertFalse(self.handle(1))
        self.assertEqual(self.q1()['status'], 'open')
        self.assertNotIn('finished', reviewsession.read_state(self.session))
        self.assertIn('new commit', self.q1()['thread'][-1]['text'])
        self.assertEqual(reviewsession.read_state(self.session)['agent']['handled'], 1)

    def test_hold_is_an_answer(self):
        self.event(1, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'C'})
        self.reply = {'ok': True, 'message': 'On hold.'}
        self.assertTrue(self.handle(1))
        self.assertEqual(self.answers, [('hold', '')])

    def test_pending_sends_are_handled_once_each_in_order(self):
        self.event(1, {'q': 'q1', 'type': 'thread', 'text': 'one'})
        self.event(2, {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'})
        self.assertTrue(reviewsession.handle_pending(self.session, self.thread, self.on_answer, self.on_comment))
        self.assertEqual(self.comments, [('', 'one')])
        self.assertEqual(self.answers, [('merge', '')])
        self.assertTrue(reviewsession.handle_pending(self.session, self.thread, self.on_answer, self.on_comment))
        self.assertEqual(len(self.answers), 1)

    def test_a_session_another_process_is_handling_is_left_to_it(self):
        self.event(1, {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'})
        with reviewsession.session_lock(self.session):
            self.assertIsNone(reviewsession.handle_pending(self.session, self.thread, self.on_answer, self.on_comment, wait=False))
        self.assertEqual(self.answers, [])

    def test_a_workers_reply_reaches_the_thread_on_sync(self):
        reviewsession.thread_add(self.thread, 'worker', 'because of X', '', 1)
        self.assertTrue(reviewsession.sync_thread(self.session, self.thread))
        self.assertIn('because of X', [m['text'] for m in self.q1()['thread']])

    def test_the_open_in_orca_terminal_is_recorded_for_the_page(self):
        reviewsession.record_terminal(self.session, 'term_1', 'brother-vm')
        self.assertEqual(json.loads((self.session / 'orca.json').read_text()), {'terminal': 'term_1', 'environment': 'brother-vm'})

    def _answered_long_ago(self):
        reviewsession.patch_state(self.session, lambda st: st.update(finished={'at': 'then', 'ts': 1.0, 'note': 'Merging.'}))
        (self.session / 'server.json').write_text(json.dumps({'url': 'http://127.0.0.1:54825/', 'port': 54825, 'pid': 4242}))

    def test_a_waiting_merge_says_why_on_its_page(self):
        self._answered_long_ago()
        reviewsession.announce(self.dir, self.task, 'http://127.0.0.1:54825/', HEAD1, self.page, self.session)
        why = 'merges after PR #11 (o/r#6), approved earlier: one approved merge at a time per repo, oldest first.'
        self.assertEqual(reviewsession.merge_waits(self.dir, self.task, why), 'http://127.0.0.1:54825/')
        reviewsession.merge_waits(self.dir, self.task, why)      # said once, not once per tick
        st = reviewsession.read_state(self.session)
        self.assertIn('PR #11', st['finished']['note'])
        self.assertEqual([m['text'] for m in st['questions'][0].get('thread', [])].count(st['finished']['note']), 1)

    def test_split_anchor(self):
        self.assertEqual(reviewsession.split_anchor('[hunk a.py] why?'), ('hunk a.py', 'why?'))
        self.assertEqual(reviewsession.split_anchor('plain'), ('', 'plain'))


class Answer(Dispatch):
    PRIMARY = 'ctx_aaaaaaaaaaaa'

    def gate(self, head_arts=None):
        arts = {'pr': '12', 'review-page': '/tmp/page', **(head_arts or {})}
        return issue(step='merge-gate', labels=['approved:grill'], comments=[block([worker('build', 'build')], arts)])

    def answer(self, choice, head=HEAD1, note=''):
        # GOD's chat answers inside Orca on the machine whose loop is up, so the tick runs at once (sf#807: outside Orca it wakes the loop)
        from tests.test_dispatch_checks import beat
        beat(self.home)
        try:
            with mock.patch.dict(os.environ, {'ORCA_TERMINAL_HANDLE': 'term_chat'}):
                return self.run_cli('review-answer', f'{REPO}#7', '--head', head, '--choice', choice, '--note', note)
        finally:
            (self.home / 'loop.beat').unlink()      # the later one-off ticks of a test run as before, with no loop

    def test_merge_records_the_approval_and_merges_at_that_head(self):
        self.seed(self.gate(), prs={'12': pr()})
        done = self.answer('merge')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertIn('approved:merge', self.labels())
        self.assertTrue(any('Approved merge by owner' in c['body'] for c in self.db()['issues'][0]['comments']))
        self.assertTrue(self.db()['issues'][0].get('closed'))

    def test_a_moved_head_still_merges_on_the_owners_merge(self):
        # owner, 7 Dec 2026: "I don't care about match head. NEVER AT ALL": Merge merges the PR as it is now
        self.seed(self.gate(), prs={'12': pr(head=HEAD2)})
        done = self.answer('merge', head=HEAD1)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('approved:merge', self.labels())
        self.assertTrue(self.db()['issues'][0].get('closed'))

    def test_send_back_sends_the_note_to_the_primary_thread(self):
        self.seed(self.gate(), prs={'12': pr()})
        done = self.answer('send-back', note='the title is wrong')
        self.assertEqual(done.returncode, 0, done.stderr)
        send = self.calls('orca', 'orchestration', 'send')
        self.assertEqual(len(send), 1)
        self.assertIn('dispatch:ctx_aaaaaaaaaaaa', send[0])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertNotIn('approved:merge', self.labels())

    def test_send_back_returns_the_task_to_build_and_the_new_head_goes_round_again(self):
        # acceptance test 4 Dec 2026: Send back left the task at merge-gate, so the reworked head never reached verify or a new page
        self.seed(self.gate(), prs={'12': pr()})
        self.assertEqual(self.answer('send-back', note='add a zero test').returncode, 0)
        self.assertIn('step:build', self.labels())
        self.assertNotIn('step:merge-gate', self.labels())
        task = ledger.parse_task(REPO, self.db()['issues'][0], steps.load_config(self.config))
        self.assertNotIn('review-page', task.artifacts)
        self.assertEqual(len(task.returns), 1)                     # counted once, not for the comment and the move
        tick = self.run_cli('tick')
        self.assertEqual([a['action'] for a in self.actions(tick)], ['wait'], tick.stderr)   # the note was this round's message
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 1)
        self.critic_decided()
        self.evidenced()
        self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        again = self.run_cli('tick')
        self.assertEqual(self.actions(again)[0], {'task': f'{REPO}#7', 'action': 'move', 'to': 'verify'})

    def test_send_back_without_a_note_still_goes(self):
        # owner, 8 Dec 2026: no NO anywhere; the worker asks him what to change
        self.seed(self.gate(), prs={'12': pr()})
        self.assertEqual(self.answer('send-back').returncode, 0)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 1)
        self.assertIn('no note', next((self.home / 'bounced').glob('*-sendback.md')).read_text())

    def test_hold_only_leaves_a_comment(self):
        self.seed(self.gate(), prs={'12': pr()})
        self.assertEqual(self.answer('hold').returncode, 0)
        self.assertIn('Hold', self.db()['issues'][0]['comments'][-1]['body'])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [])
        self.assertNotIn('approved:merge', self.labels())

    def test_a_task_past_the_gate_takes_no_answer(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        self.assertEqual(self.answer('merge').returncode, 1)

    def test_send_back_carries_the_comments_as_the_note(self):
        self.seed(self.gate(), prs={'12': pr()})
        th = self.home / 'review-threads' / f'{REPO.replace("/", "__")}-7.json'
        reviewsession.thread_add(th, 'owner', 'rename the node', 'graph 1 node pin')
        self.assertEqual(self.answer('send-back').returncode, 0)     # no typed note: the comments are the note
        body = next((self.home / 'bounced').glob('*-sendback.md')).read_text()
        self.assertIn('[graph 1 node pin] rename the node', body)


SERVER = reviewsession.grill_home() / 'server.mjs'


class ServedPages:
    """The one page server (bin/factory serve, ADR 0046) on a free port for this test's state dir; every page url points at it."""
    def setUp(self):
        super().setUp()
        import socket
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            port = s.getsockname()[1]
        self.pages = f'http://127.0.0.1:{port}'
        self.env = {'GRILL_WITH_UI': str(reviewsession.grill_home()), 'FACTORY_PAGES': self.pages, 'GOD_HOME': str(self.home)}
        for k, v in self.env.items():
            self.addCleanup(os.environ.__setitem__, k, os.environ[k]) if k in os.environ else self.addCleanup(os.environ.pop, k, None)
            os.environ[k] = v
        self.server = subprocess.Popen([sys.executable, str(ROOT / 'bin' / 'factory'), 'serve', '--port', str(port)],
                                       env=self.cli_env(),
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.server.wait)
        self.addCleanup(self.server.terminate)
        import time
        end = time.time() + 15
        while time.time() < end:
            try:
                urllib.request.urlopen(self.pages + '/w/x/y/1/', timeout=2)
            except urllib.error.HTTPError:
                break       # it answers (404: nothing waits on that task)
            except OSError:
                time.sleep(0.1)




@unittest.skipUnless(SERVER.is_file() and shutil.which('node'), 'grill-with-ui and node are needed to serve a session')
class Open(ServedPages, Dispatch):
    """The whole path: the page opens as a grill-with-ui session on the one page server (ADR 0046), a Send from the page is an event its
    hook answers."""
    def serve(self, workers=True, page_name='index.html'):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review of the PR</body></html>')
        recorded = page if page_name == '' else page / page_name
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')] if workers else [], {'pr': '12', 'review-page': str(recorded)})]), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.calls('open')[0][-1]

    def send(self, url, *actions):
        code, out = post(url + 'send', {'actions': list(actions)})
        self.assertEqual(code, 200, out)
        return out['seq']

    def wait_handled(self, url, seq):
        import time
        end = time.time() + 20
        while time.time() < end:
            st = json.loads(urllib.request.urlopen(url + 'state').read())
            if st['agent']['handled'] >= seq:
                return st
            time.sleep(0.2)
        self.fail('the page server did not handle the event')

    def test_a_page_opens_as_a_grill_session_and_the_page_is_framed_not_squeezed(self):
        url = self.serve()
        self.assertEqual(url, self.pages + '/w/acme/app/7/merge/')
        self.assertEqual(len(self.calls('open')), 1)
        st = json.loads(urllib.request.urlopen(url + 'state').read())
        self.assertIn('review', st)
        self.assertEqual(st['questions'][0]['options'][0]['k'], 'A')
        self.assertIn('review of the PR', urllib.request.urlopen(url + 'review/index.html').read().decode())
        self.assertIn('review-frame', urllib.request.urlopen(url).read().decode())
        self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)

    def test_a_page_recorded_as_its_index_html_is_still_served(self):
        url = self.serve()
        self.assertEqual(urllib.request.urlopen(url + 'review/index.html').status, 200)

    def test_the_merge_pick_merges_at_the_head(self):
        url = self.serve()
        seq = self.send(url, {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'})
        st = self.wait_handled(url, seq)
        self.assertEqual(st['questions'][0]['status'], 'answered', st)
        self.run_cli('tick')        # the page server is outside Orca: it records the Merge and wakes the loop, whose tick merges (sf#807)
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])

    def test_a_comment_is_sent_to_the_primary_thread_and_its_reply_shows_on_the_page(self):
        url = self.serve()
        seq = self.send(url, {'q': 'q1', 'type': 'thread', 'text': '[hunk a.py] why?'})
        self.wait_handled(url, seq)
        send = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(send), 1)
        body = Path(send[0][send[0].index('--body-file') + 1]).read_text()
        self.assertIn('hunk a.py', body)
        self.assertIn('review-reply', body)
        done = self.run_cli('review-reply', f'{REPO}#7', '--to', '1', '--text', 'because')
        self.assertEqual(done.returncode, 0, done.stderr)
        import time
        end = time.time() + 10
        while time.time() < end:
            thread = json.loads(urllib.request.urlopen(url + 'state').read())['questions'][0]['thread']
            if len(thread) == 2:
                break
            time.sleep(0.2)
        self.assertEqual([(m['who'], m['text']) for m in thread], [('user', '[hunk a.py] why?'), ('agent', 'because')])

    def test_open_in_orca_switches_to_the_worker_terminal(self):
        url = self.serve()
        self.wait_handled(url, 0)
        import time
        end = time.time() + 10
        while time.time() < end and not json.loads(urllib.request.urlopen(url + 'state').read()).get('canOpenAgent'):
            time.sleep(0.2)
        self.assertTrue(json.loads(urllib.request.urlopen(url + 'state').read()).get('canOpenAgent'))

    def test_a_chat_worker_opens_its_worktree(self):
        # owner, 5 Dec 2026: Open in Orca did nothing for a chat worker, which is not a terminal
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>x</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': str(page)})]), prs={'12': pr()})
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {'ctx_aaaaaaaaaaaa': {
            'liveness': 'live', 'stage': 'input_accepted', 'terminal': 'structworker_1',
            'workspace': 'repo1::/Users/x/Workspace/app/worktrees/app/app-7-build'}}}
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        url = self.calls('open')[0][-1]
        code, out = post(url + 'open-agent', {})
        self.assertEqual(code, 200, out)
        act = self.calls('orca', 'worktree', 'activate')
        self.assertEqual(len(act), 1)
        self.assertIn('path:/Users/x/Workspace/app/worktrees/app/app-7-build', act[0])

    def test_the_page_has_an_open_in_orca_button_that_raises_orca(self):
        url = self.serve()
        self.assertIn('open-agent', urllib.request.urlopen(url).read().decode())
        self.assertTrue(post(url + 'open-agent', {})[1]['ok'])
        if sys.platform == 'darwin':
            self.assertEqual(len(self.calls('open', '-a', 'Orca')), 1)


if __name__ == '__main__':
    unittest.main()
