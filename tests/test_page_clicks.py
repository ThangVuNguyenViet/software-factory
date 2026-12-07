"""#717: an owner's click on a review or ask page is handled by the page server's on-send hook at once, and by the next tick when no
handler ran; there is no listener process to die. On 6 Dec 2026 the listeners for software-factory#662 and #649 died as zombies of the
loop, still looked alive, and the owner's Merge clicks sat in events.jsonl unhandled for hours."""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
import urllib.request
from unittest import mock
from pathlib import Path
from types import SimpleNamespace

from dispatcher import askgrill, askpage, reviewsession
from tests.test_dispatch_merge import HEAD1, block, issue, pr, worker
from tests.test_dispatch_review_serve import post
from tests.test_dispatch_tracer import REPO, Dispatch

MERGE = {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'}


def save_click(session: Path, seq: int, *actions) -> None:
    """A Send as the page server writes it to events.jsonl."""
    with (Path(session) / 'events.jsonl').open('a') as f:
        f.write(json.dumps({'type': 'send', 'seq': seq, 'at': 'now', 'session': str(session), 'actions': list(actions)}) + '\n')


class Gate(Dispatch):
    def page(self) -> Path:
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review of the PR</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': str(page)})]), prs={'12': pr()})
        return page

    def info(self) -> Path:
        return self.home / 'review-serve' / f'{REPO.replace("/", "__")}-7.json'


class TickBackstop(Gate):
    def test_a_click_saved_while_no_handler_ran_is_handled_by_the_next_tick(self):
        page = self.page()
        session = reviewsession.create(self.home, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}), page, HEAD1)
        stuck = subprocess.Popen(['sleep', '60'])      # what the dispatcher believes serves the page: alive, and handling nothing
        self.addCleanup(stuck.kill)
        self.info().parent.mkdir(parents=True, exist_ok=True)
        self.info().write_text(json.dumps({'task': f'{REPO}#7', 'url': 'http://127.0.0.1:9/', 'pid': stuck.pid, 'server_pid': stuck.pid,
                                           'head': HEAD1, 'page': str(page), 'session': str(session)}))
        save_click(session, 1, MERGE)
        done = self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']], done.stderr)
        st = reviewsession.read_state(session)
        self.assertEqual(st['agent']['handled'], 1)
        self.assertEqual(st['questions'][0]['status'], 'answered')


class FromBefore717(Gate):
    """Critic of #732 at 9623740: an info file written before #717 names no task and no session, so the backstop skipped its page and
    its listener kept running; on 7 Dec 2026 eight such pages waited on this Mac."""
    def test_a_page_served_before_the_change_is_handled_by_the_tick_and_its_listener_stopped(self):
        page = self.page()
        session = reviewsession.create(self.home, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}), page, HEAD1)
        listener = subprocess.Popen(['sleep', '60'])        # the old review-serve listener: alive, handling nothing
        self.addCleanup(listener.kill)
        self.info().parent.mkdir(parents=True, exist_ok=True)
        self.info().write_text(json.dumps({'url': 'http://127.0.0.1:9/', 'pid': listener.pid, 'server_pid': listener.pid,
                                           'head': HEAD1, 'page': str(page)}))
        save_click(session, 1, MERGE)
        done = self.run_cli('tick')
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']], done.stderr)
        self.assertEqual(reviewsession.read_state(session)['agent']['handled'], 1)
        self.assertIsNotNone(listener.wait(timeout=5))      # stopped: two handlers never race on one session


class WorkerReply(Gate):
    """Spec item 3: a VM worker's reply on the issue reaches the served page's thread from the tick."""
    def test_a_reply_on_the_issue_reaches_the_page_on_the_next_tick(self):
        page = self.page()
        db = json.loads(self.state_file.read_text())
        db['issues'][0]['comments'].append({'body': '<!-- dispatch:review-reply to=1 -->\nReply on the review page: because of X',
                                            'url': 'https://x/issues/7#issuecomment-1'})
        self.state_file.write_text(json.dumps(db))
        session = reviewsession.create(self.home, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}), page, HEAD1)
        served = subprocess.Popen(['sleep', '60'])          # stands for the page server: alive, so the tick keeps the page as it is
        self.addCleanup(served.kill)
        self.info().parent.mkdir(parents=True, exist_ok=True)
        self.info().write_text(json.dumps({'task': f'{REPO}#7', 'url': 'http://127.0.0.1:9/', 'server_pid': served.pid,
                                           'head': HEAD1, 'page': str(page), 'session': str(session)}))
        done = self.run_cli('tick')
        thread = reviewsession.read_state(session)['questions'][0]['thread']
        self.assertEqual([(m['who'], m['text']) for m in thread], [('agent', 'because of X')], done.stderr)


SERVER = reviewsession.grill_home() / 'server.mjs'


@unittest.skipUnless(SERVER.is_file() and 'on-send.json' in SERVER.read_text(), 'grill-with-ui with the on-send hook is needed')
class Hook(Gate):
    def run_cli(self, *args, **kw):
        with mock.patch.dict(os.environ, {'GRILL_WITH_UI': str(reviewsession.grill_home()), 'ORCA_CLI_COMMAND': str(self.bin / 'orca')}):
            return super().run_cli(*args, **kw)

    def test_the_page_servers_hook_handles_a_click_without_a_tick(self):
        self.page()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        url = self.calls('open')[0][-1]
        pid = json.loads(self.info().read_text()).get('pid')
        if pid:                     # a listener process (before #717): stopped, so only the page server is left
            os.kill(int(pid), signal.SIGTERM)
        code, out = post(url + 'send', {'actions': [MERGE]})
        self.assertEqual(code, 200, out)
        end, st = time.time() + 20, {}
        while time.time() < end:
            st = json.loads(urllib.request.urlopen(url + 'state').read())
            if st['agent']['handled'] >= out['seq'] and self.calls('gh', 'pr', 'merge'):
                break
            time.sleep(0.2)
        self.assertEqual(st['agent']['handled'], out['seq'])
        self.assertEqual(self.calls('gh', 'pr', 'merge'), [['gh', 'pr', 'merge', '12', '-R', REPO, '--merge']])
        self.assertTrue(st.get('handler'))      # the page shows Saved / Handled, never "listening"



@unittest.skipUnless(SERVER.is_file() and 'on-send.json' in SERVER.read_text(), 'grill-with-ui with the on-send hook is needed')
class DeadServer(Gate):
    """#765 (ticket 2 of #721): on 7 Dec 2026 the page servers of sf#709, sf#703, carehub#1157 and paino#173 had died while their
    listeners lived, and the tick kept them as running until they were served again by hand. A dead server_pid is a dead page."""
    def run_cli(self, *args, **kw):
        with mock.patch.dict(os.environ, {'GRILL_WITH_UI': str(reviewsession.grill_home()), 'ORCA_CLI_COMMAND': str(self.bin / 'orca')}):
            return super().run_cli(*args, **kw)

    def test_a_page_whose_server_died_is_served_again_by_the_next_tick_though_its_listener_lives(self):
        page = self.page()
        session = reviewsession.create(self.home, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}), page, HEAD1)
        listener = subprocess.Popen(['sleep', '60'])        # the listener: alive
        self.addCleanup(listener.kill)
        server = subprocess.Popen(['true'])
        server.wait()                                       # the page server: exited
        self.info().parent.mkdir(parents=True, exist_ok=True)
        self.info().write_text(json.dumps({'task': f'{REPO}#7', 'url': 'http://127.0.0.1:9/', 'pid': listener.pid, 'server_pid': server.pid,
                                           'head': HEAD1, 'page': str(page), 'session': str(session)}))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        got = json.loads(self.info().read_text())
        self.addCleanup(lambda: subprocess.run(['kill', str(got['server_pid'])], capture_output=True))
        self.assertNotEqual(got['server_pid'], server.pid)
        self.assertNotEqual(got['url'], 'http://127.0.0.1:9/')
        self.assertIn('questions', json.loads(urllib.request.urlopen(got['url'] + 'state', timeout=5).read()))   # the page answers again

    def test_a_page_whose_server_died_is_served_again_though_its_task_is_quiet(self):
        """The live check of #765: a merge-gate task with nothing new is skipped by the tick for up to 15 minutes, and its dead page with it."""
        self.page()
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        first = json.loads(self.info().read_text())
        os.kill(int(first['server_pid']), signal.SIGTERM)
        end = time.time() + 10
        while time.time() < end and subprocess.run(['kill', '-0', str(first['server_pid'])], capture_output=True).returncode == 0:
            time.sleep(0.1)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn('"skipped": 0', done.stderr)          # the task was looked at again, not skipped as quiet
        got = json.loads(self.info().read_text())
        self.addCleanup(lambda: subprocess.run(['kill', str(got['server_pid'])], capture_output=True))
        self.assertNotEqual(got['server_pid'], first['server_pid'])
        self.assertIn('questions', json.loads(urllib.request.urlopen(got['url'] + 'state', timeout=5).read()))

class Pending(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        page = self.dir / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html></html>')
        self.session = reviewsession.create(self.dir, SimpleNamespace(repo=REPO, number=7, title='T', artifacts={'pr': '12'}), page, HEAD1)
        self.answers = []

    def on_answer(self, choice, note):
        self.answers.append(choice)
        return {'ok': True, 'message': 'Merging.'}

    def test_a_second_click_after_the_answer_changes_nothing(self):
        save_click(self.session, 1, MERGE)
        save_click(self.session, 2, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'C'})
        handle = lambda: reviewsession.handle_pending(self.session, self.dir / 'thread.json', self.on_answer, lambda a, t: {'ok': True})
        self.assertTrue(handle())
        self.assertTrue(handle())           # the hook and the tick both ran: still one answer
        self.assertEqual(self.answers, ['merge'])
        st = reviewsession.read_state(self.session)
        self.assertEqual(st['agent']['handled'], 2)
        self.assertEqual(st['finished']['note'], 'Merging.')


class OneWriter(Pending):
    """Critic of #732: the tick's reply sync wrote state.json outside the session lock, so a hook's answer written in between was lost
    and the click handled again."""
    def test_replies_wait_for_the_session_lock_and_never_overwrite_the_answer(self):
        thread = self.dir / 'thread.json'
        pulled = []

        def pull():
            pulled.append(1)
            reviewsession.thread_add(thread, 'worker', 'because of X', '', 1)
        save_click(self.session, 1, MERGE)
        with reviewsession.session_lock(self.session):
            self.assertIsNone(reviewsession.sync_replies(self.session, thread, pull, wait=False))   # the hook holds it: the tick leaves it
        self.assertEqual(pulled, [])
        reviewsession.handle_pending(self.session, thread, self.on_answer, lambda a, t: {'ok': True})
        reviewsession.sync_replies(self.session, thread, pull, wait=False)
        st = reviewsession.read_state(self.session)
        self.assertEqual((st['finished']['note'], st['agent']['handled']), ('Merging.', 1))
        self.assertIn('because of X', [m['text'] for m in st['questions'][0]['thread']])


class AskBackstop(unittest.TestCase):
    def test_an_ask_click_left_unhandled_is_handled_by_the_tick_once(self):
        state = Path(tempfile.mkdtemp())
        ask = askpage.create(state, 'k', 'ask', 'Ship it?', askpage.options_of(['Go | ship', 'Hold']), 'context', 'a/b#1', 'T')
        session = askgrill.create(state, ask)
        save_click(session, 1, {'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'})
        got = []

        def on(i, label, text):
            got.append((i, label))
            askpage.mark_answered(state, i, label, text)
            return {'ok': True, 'message': 'Sent.'}
        self.assertEqual(askgrill.pump_all(state, on), [ask['id']])
        save_click(session, 2, {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'B'})
        askgrill.pump_all(state, on)
        askgrill.pump(state, ask, on)
        self.assertEqual(got, [(ask['id'], 'Go')])
        self.assertEqual(reviewsession.read_state(session)['agent']['handled'], 2)


if __name__ == '__main__':
    unittest.main()
