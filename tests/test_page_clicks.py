"""#717: an owner's click on a review or ask page is handled by the page server's on-send hook at once, and by the next tick when no
handler ran; there is no listener process to die. On 6 Dec 2026 the listeners for software-factory#662 and #649 died as zombies of the
loop, still looked alive, and the owner's Merge clicks sat in events.jsonl unhandled for hours."""
import json
import os
import signal
import subprocess
import sys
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


@unittest.skipUnless(SERVER.is_file() and 'on-send.json' in SERVER.read_text(), 'grill-with-ui with the on-send hook is needed')
class AnsweredWhileTheMergeWaits(Gate):
    """8 Dec 2026: the owner pressed Merge on carehub#1267's page (PR #1307) at 17:39; the merge waited its turn behind PR #1241, which
    conflicted with main, and the tick's reap stopped the page five minutes after his answer. Both waiting list and Needs you still
    linked it, so the page he came back to was dead. The page stays up, says why the merge waits, and comes back when its server dies."""
    def run_cli(self, *args, **kw):
        with mock.patch.dict(os.environ, {'GRILL_WITH_UI': str(reviewsession.grill_home()), 'ORCA_CLI_COMMAND': str(self.bin / 'orca')}):
            return super().run_cli(*args, **kw)

    def server_up(self, got) -> bool:
        try:
            return 'questions' in json.loads(urllib.request.urlopen(got['url'] + 'state', timeout=5).read())
        except OSError:
            return False

    def test_an_answered_page_stays_up_and_says_why_while_the_merge_waits_its_turn(self):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review of the PR</body></html>')
        base = {**block([worker('build', 'build')], {'pr': '11'}), 'url': 'https://x/issues/8#issuecomment-56'}
        older = issue(number=8, step='merge-gate', labels=['approved:grill', 'approved:merge'], comments=[base])
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': str(page)})]), older,
                  prs={'12': pr(), '11': pr(head='c' * 40)})
        self.merge_fails('HTTP 502')            # PR #11 keeps its turn and does not merge, as PR #1241 did
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        first = json.loads(self.info().read_text())
        self.addCleanup(lambda: subprocess.run(['kill', str(json.loads(self.info().read_text())['server_pid'])], capture_output=True))
        self.assertTrue(self.server_up(first))
        done = self.run_cli('approve', f'{REPO}#7', 'merge', '--answer', 'Merge (review page)')
        self.assertEqual(done.returncode, 0, done.stderr)
        session = Path(first['session'])
        reviewsession.patch_state(session, lambda st: st.update(finished={'at': 'then', 'ts': time.time() - 3600, 'note': 'Merging.'}))
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('gh', 'pr', 'merge', '12'), [], done.stdout + done.stderr + str(self.calls('gh', 'pr', 'merge')))
        got = json.loads(self.info().read_text())
        self.assertEqual(got['server_pid'], first['server_pid'])
        self.assertTrue(self.server_up(got), done.stderr)            # answered an hour ago, still served while the merge waits
        st = json.loads(urllib.request.urlopen(got['url'] + 'state', timeout=5).read())
        self.assertTrue(st['intent'].startswith(reviewsession.MERGE_WAIT), st['intent'])
        self.assertIn('PR #11', st['intent'])
        os.kill(int(got['server_pid']), signal.SIGTERM)           # the server dies (a reboot, a kill) while the merge still waits
        end = time.time() + 10
        while time.time() < end and subprocess.run(['kill', '-0', str(got['server_pid'])], capture_output=True).returncode == 0:
            time.sleep(0.1)
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        back = json.loads(self.info().read_text())
        self.assertNotEqual(back['server_pid'], got['server_pid'])
        self.assertTrue(self.server_up(back), done.stderr)


class Reap(unittest.TestCase):
    def test_a_kept_session_is_never_stopped_even_long_after_its_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / 'review-sessions' / 'acme__app-7-aaaaaaaa'
            session.mkdir(parents=True)
            (session / 'server.json').write_text('{}')
            (session / 'state.json').write_text(json.dumps({'questions': [], 'finished': {'ts': time.time() - 3600}}))
            other = Path(tmp) / 'review-sessions' / 'acme__app-8-bbbbbbbb'
            other.mkdir(parents=True)
            (other / 'server.json').write_text('{}')
            (other / 'state.json').write_text(json.dumps({'questions': [], 'finished': {'ts': time.time() - 3600}}))
            with mock.patch.object(reviewsession, 'serves', return_value=999999), mock.patch.object(os, 'kill') as kill:
                stopped = reviewsession.reap(Path(tmp), {str(session)})
            self.assertEqual(stopped, [str(other)])
            kill.assert_called_once_with(999999, 15)


class PendingSession(unittest.TestCase):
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


class Pending(PendingSession):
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


class ReplySyncLock(PendingSession):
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


ROOT = Path(__file__).resolve().parent.parent


def child(code: str) -> subprocess.Popen:
    """Another process on the same session: the tick, a hold, a reply (pipes for stdin and stdout)."""
    return subprocess.Popen([sys.executable, '-c', f'import sys; sys.path.insert(0, {str(ROOT)!r})\n{code}'], stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, text=True)


class OneWriter(unittest.TestCase):
    """sf#755 (ADR 0034): a page session's state.json has one writer, reviewsession.patch_state, and it takes the session lock itself.
    On #717 two actors wrote the file and only one took the lock; a stale copy written back loses the answer, and the next pass carries
    the Merge out again."""
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html>review</html>')
        self.session = reviewsession.create(self.root, SimpleNamespace(repo=REPO, number=7, title='Add the thing', artifacts={'pr': '12'}),
                                            page, HEAD1)
        self.thread = self.root / 'thread.json'

    def test_a_write_from_another_process_never_loses_the_owners_answer(self):
        # the other process (the tick holding the page for an update with main) reads state.json, then waits inside its write
        other = child(f'''from pathlib import Path
from dispatcher import reviewsession
def fn(st):
    st['intent'] = 'Updating with main'
    print('inside', flush=True)
    sys.stdin.readline()
reviewsession.patch_state(Path({str(self.session)!r}), fn)''')
        self.addCleanup(other.kill)
        self.assertEqual(other.stdout.readline().strip(), 'inside')
        save_click(self.session, 1, MERGE)
        carried = []

        def merge(choice, note):
            carried.append(choice)
            return {'ok': True, 'message': 'Merging.'}
        reviewsession.handle_pending(self.session, self.thread, merge, lambda a, t: {'ok': True}, wait=False)   # the page's hook
        other.stdin.write('go\n')
        other.stdin.flush()
        self.assertEqual(other.wait(timeout=20), 0)
        reviewsession.handle_pending(self.session, self.thread, merge, lambda a, t: {'ok': True})              # the tick's backstop
        st = reviewsession.read_state(self.session)
        self.assertEqual(carried, ['merge'])                 # carried out once
        self.assertEqual((st['questions'][0]['status'], st['agent']['handled'], st['intent']), ('answered', 1, 'Updating with main'))

    def test_a_write_inside_the_session_lock_does_not_wait_on_itself(self):
        # bin/dispatch review-reply: a worker's reply is written and synced while the reply holds the lock
        nested = child(f'''from pathlib import Path
from dispatcher import reviewsession
s = Path({str(self.session)!r})
with reviewsession.session_lock(s):
    reviewsession.thread_add(s / 'thread.json', 'worker', 'Done, pushed.')
    reviewsession.sync_thread(s, s / 'thread.json')
    reviewsession.patch_state(s, lambda st: st.__setitem__('intent', 'replied'))
print('ok', flush=True)''')
        self.addCleanup(nested.kill)
        try:
            out, _ = nested.communicate(timeout=20)
        except subprocess.TimeoutExpired:
            self.fail('patch_state inside session_lock waited on its own lock')
        self.assertEqual(out.strip(), 'ok')
        st = reviewsession.read_state(self.session)
        self.assertEqual((st['intent'], [m['text'] for m in st['questions'][0]['thread']]), ('replied', ['Done, pushed.']))


class AskOpenedMark(unittest.TestCase):
    """sf#755: the tick opens an ask's page from the copy it read, and its "opened" mark must not write back that copy over an answer
    the page's hook saved meanwhile (the hook and the tick are separate processes since ADR 0033)."""
    def test_the_ticks_opened_mark_keeps_an_answer_saved_meanwhile(self):
        state = Path(tempfile.mkdtemp())
        ask = askpage.create(state, 'k', 'ask', 'Ship it?', askpage.options_of(['Go | ship', 'Hold']), 'context', 'a/b#1', 'T')
        code = f'''from dispatcher import askpage
askpage.mark_answered({str(state)!r}, {ask["id"]!r}, 'Go')'''

        def chrome(url):        # while Chrome opens the page, the owner answers it and the hook records the answer
            done = child(code)
            done.communicate(timeout=20)
        with mock.patch.object(askpage, 'ensure_server', lambda state, argv, wait=10.0: 'http://localhost:9/t/'):
            askpage.attend(state, ['true'], now=1_000_000.0, opener=chrome)
        got = askpage.load(state, ask['id'])
        self.assertEqual(((got['answered'] or {}).get('label'), got['opened']), ('Go', 1_000_000.0))


if __name__ == '__main__':
    unittest.main()
