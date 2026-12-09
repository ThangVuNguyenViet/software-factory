"""A Send on a grill page served by the one page server (ADR 0046): his words go in the Orca message to the session's agent, else on
the task's issue for the next worker (owner, 9 Dec 2026), else to Factory; a Send is delivered once; the waiting list then says it was sent, with his words, so the Needs-you item moves on."""
import json
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import askpage, grillpages  # noqa: E402


class Send(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.state = self.root / 'god'
        self.state.mkdir()
        self.addCleanup(setattr, grillpages, 'SENDS', grillpages.SENDS)
        grillpages.SENDS = self.state / 'page-sends.json'
        self.calls = self.root / 'calls.jsonl'
        self.orca = self.root / 'orca'
        self.fail_to = ''
        self.write_orca()
        self.gh = self.root / 'bin' / 'gh'
        self.gh.parent.mkdir()
        self.write_gh()
        import os
        from unittest import mock
        patcher = mock.patch.dict(os.environ, {'PATH': f'{self.gh.parent}:{os.environ["PATH"]}'})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.session_dir = self.root / 'session'
        self.session_dir.mkdir()
        (self.session_dir / 'state.json').write_text(json.dumps({'topic': 'Onboarding', 'agent': {'handled': 0}, 'questions': [
            {'id': 'q1', 'title': 'Which plan comes first?'}, {'id': 'q2', 'title': 'Keep the trial?'}]}))
        (self.session_dir / 'events.jsonl').touch()
        (self.session_dir / 'orca.json').write_text(json.dumps({'agentSession': 'abc', 'terminal': 't1'}))
        self.session = grillpages.Session(self.session_dir, 'local', 'grill:a/b#7')
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'title': 'Onboarding', 'url': 'http://localhost:8765/w/a/b/7/grill/',
                                            'what': 'the design session', 'since': time.time() - 60}])

    def write_orca(self, refuse: str = ''):
        """A fake orca CLI: records each call; refuses a send to `refuse`."""
        self.orca.write_text(f'#!{sys.executable}\nimport json, sys\nopen({str(self.calls)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
                             f'sys.exit(1 if {refuse!r} and {refuse!r} in sys.argv else 0)\n')
        self.orca.chmod(self.orca.stat().st_mode | stat.S_IEXEC)

    def write_gh(self, ok: bool = True):
        self.gh.write_text(f'#!{sys.executable}\nimport json, sys\nopen({str(self.root / "gh.jsonl")!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n'
                           f'sys.exit({0 if ok else 1})\n')
        self.gh.chmod(0o755)

    def on_issue(self) -> list:
        f = self.root / 'gh.jsonl'
        return [json.loads(l) for l in f.read_text().splitlines()] if f.exists() else []

    def sent(self) -> list:
        return [json.loads(l) for l in self.calls.read_text().splitlines()] if self.calls.exists() else []

    def test_two_deliveries_at_once_send_his_words_once(self):
        """The Send's own request and the minute loop deliver on two threads; the slow Orca send leaves both a wide window."""
        import threading
        self.orca.write_text(f'#!{sys.executable}\nimport json, sys, time\ntime.sleep(0.5)\n'
                             f'open({str(self.calls)!r}, "a").write(json.dumps(sys.argv[1:]) + "\\n")\n')
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'}])
        runs = [threading.Thread(target=grillpages.deliver, args=(self.session, 'a/b#7'), kwargs={'orca': str(self.orca)}) for _ in range(2)]
        [t.start() for t in runs]
        [t.join() for t in runs]
        self.assertEqual(len(self.sent()), 1)

    def test_a_hung_orca_puts_his_words_on_the_issue(self):
        from unittest import mock
        self.orca.write_text(f'#!{sys.executable}\nimport time\ntime.sleep(20)\n')
        grillpages.save_send(self.session, [{'q': 'q2', 'type': 'thread', 'text': 'only for new shops'}])
        with mock.patch.object(grillpages, 'SEND_TIMEOUT', 1):
            got = grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        self.assertEqual(got['to'], 'the issue')
        (call,) = self.on_issue()
        self.assertIn('only for new shops', ' '.join(call))

    def test_a_handler_that_fails_runs_again_until_it_succeeds(self):
        """A review or ask page's handler: a failure is not a delivery, so the minute loop hands the Send to it again (round 3, B1)."""
        runs = self.root / 'runs'
        hook = self.root / 'hook'
        hook.write_text(f'#!{sys.executable}\nimport sys\nf = open({str(runs)!r}, "a+"); f.seek(0); n = len(f.read()); f.write("x")\n'
                        'sys.exit(1 if n == 0 else 0)\n')
        hook.chmod(0o755)
        (self.session_dir / 'on-send.json').write_text(json.dumps({'argv': [str(hook)]}))
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'thread', 'text': 'one more'}])
        self.assertEqual(grillpages.deliver(self.session, 'a/b#7'), {'seq': 1, 'to': 'handler-failed'})
        self.assertEqual(grillpages.delivered(self.session), 0)
        self.assertEqual(grillpages.deliver(self.session, 'a/b#7')['to'], 'handler')
        self.assertEqual((grillpages.delivered(self.session), runs.read_text()), (1, 'xx'))
        self.assertIsNone(grillpages.deliver(self.session, 'a/b#7'))

    def test_the_page_says_where_his_send_went(self):
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'}])
        st = json.loads(grillpages.state(self.session))
        self.assertEqual((st.get('delivered'), st['saved']), (None, 1))       # saved, not gone out yet: the page says so
        grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        st = json.loads(grillpages.state(self.session))
        self.assertEqual((st['delivered'], st['saved']), ({'seq': 1, 'to': 'worker'}, 1))
        self.assertIn("'the issue': 'is on the issue", grillpages.KEEPER)       # the page's words for each place his Send can go

    def test_his_words_reach_the_agent_once_and_the_waiting_list_says_so(self):
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'accept', 'option': 'A'},
                                            {'q': 'q2', 'type': 'thread', 'text': 'only for new shops'}])
        got = grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        self.assertEqual((got['seq'], got['to']), (1, 'worker'))
        (call,) = self.sent()
        self.assertEqual(call[call.index('--to') + 1], 'orca_session_id:abc')
        body = call[call.index('--body') + 1]
        self.assertIn('q1 (Which plan comes first?): answered A (the recommendation)', body)
        self.assertIn('q2 (Keep the trial?): "only for new shops"', body)
        self.assertIn('http://localhost:8765/w/a/b/7/', body)
        self.assertIsNone(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca)))     # delivered once: a second pass sends nothing
        self.assertEqual(len(self.sent()), 1)
        (item,) = askpage.waiting(self.state)['items']
        self.assertEqual(item['sent'], 'the worker')
        self.assertIn('only for new shops', item['said'])

    def test_a_send_the_agent_cannot_take_goes_on_the_issue_for_the_next_worker(self):
        self.write_orca(refuse='orca_session_id:abc')
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': 'Pro first'}])
        got = grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        self.assertEqual(got['to'], 'the issue')
        (comment,) = self.on_issue()
        self.assertEqual(comment[:5], ['issue', 'comment', '7', '-R', 'a/b'])
        self.assertTrue(comment[-1].startswith(askpage.NEXT_WORKER_FIRST))
        self.assertIn('Pro first', comment[-1])
        self.assertEqual(askpage.waiting(self.state)['items'][0]['sent'], 'the issue')     # Needs you moves on, saying where

    def test_with_no_agent_and_no_issue_it_goes_to_factory(self):
        self.write_orca(refuse='orca_session_id:abc')
        self.write_gh(ok=False)
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': 'Pro first'}])
        self.assertEqual(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))['to'], 'Factory')

    def test_a_retried_send_is_saved_once_and_delivered_once(self):
        # 9 Dec 2026: the #1179 page saved one Send seven times; the page keeps one id per Send until it hears back
        actions = [{'q': 'q8', 'type': 'answer', 'kind': 'accept', 'option': 'A'}]
        self.assertEqual(grillpages.save_send(self.session, actions, 'send-1'), 1)
        self.assertEqual(grillpages.save_send(self.session, actions, 'send-1'), 1)
        self.assertEqual(grillpages.save_send(self.session, actions, 'send-2'), 2)
        self.assertEqual([e.get('id') for e in grillpages.events(self.session)], ['send-1', 'send-2'])
        grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))
        (call,) = self.sent()
        self.assertEqual(call[call.index('--body') + 1].count('answered A'), 2)

    def test_a_send_nobody_took_is_delivered_by_a_later_pass(self):
        self.write_orca(refuse='--to')      # Orca and GitHub are down: every send fails
        self.write_gh(ok=False)
        grillpages.save_send(self.session, [{'q': 'q1', 'type': 'answer', 'kind': 'text', 'text': 'Pro first'}])
        self.assertIsNone(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca)))
        self.assertFalse(askpage.waiting(self.state)['items'][0].get('said'))
        self.write_orca()
        self.assertEqual(grillpages.deliver(self.session, 'a/b#7', orca=str(self.orca))['to'], 'worker')


class RemoteSession(unittest.TestCase):
    """Owner, 9 Dec 2026: requests to the page server died in subprocess.TimeoutExpired from ssh to my-pc. A session on another machine
    is answered from its copy on the Mac; ssh runs only in the background."""
    def test_a_request_never_waits_on_ssh(self):
        import queue
        from unittest import mock
        tmp = Path(tempfile.mkdtemp())
        later = queue.Queue()           # the background thread's jobs, kept here unrun: ssh never runs in the request
        with mock.patch.object(grillpages, 'MIRROR', tmp / 'm'), mock.patch.object(grillpages, '_jobs', lambda: later):
            s = grillpages.Session('/home/x/sessions/one', 'my-pc', 'grill:a/b#7')
            self.assertFalse(s.exists('state.json'))        # not copied yet: no page, at once, and a pull is queued
            s.copy.mkdir(parents=True)
            (s.copy / 'state.json').write_text('{}')
            self.assertEqual(s.read('state.json'), b'{}')
            s.append('events.jsonl', '{"seq": 1}\n')         # a Send is kept here and pushed in the background
            self.assertEqual((s.copy / 'events.jsonl').read_text(), '{"seq": 1}\n')
        self.assertEqual(later.qsize(), 2)                    # one pull (at most every 10 seconds) and the push


if __name__ == '__main__':
    unittest.main()
