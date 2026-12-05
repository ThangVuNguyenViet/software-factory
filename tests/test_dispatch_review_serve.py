"""#553: the review page is served on localhost with Merge, Send back and Hold buttons (ADR 0021). A click records the owner's answer;
Merge goes through the dispatcher's own merge at the head the page was built for, no model call."""
import json
import os
import signal
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from dispatcher import ledger, reviewserve, steps
from tests.test_dispatch_merge import HEAD1, HEAD2, block, issue, pr, worker
from tests.test_dispatch_tracer import REPO, Dispatch


def post(url, body):
    req = urllib.request.Request(url, json.dumps(body).encode(), {'content-type': 'application/json'})
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read())


class Server(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / 'index.html').write_text('<html><body><h1>Review</h1></body></html>')
        (self.dir / 'shot.png').write_bytes(b'png')
        (self.dir.parent / 'secret.txt').write_text('no')
        self.got = []
        self.server = reviewserve.ReviewServer(self.dir, lambda c, n: (self.got.append((c, n)) or {'ok': True, 'message': 'Done.'}))
        self.thread = threading.Thread(target=self.server.run, args=(20,), daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.answered = True
        self.thread.join(5)

    def get(self, path):
        return urllib.request.urlopen(self.server.url + path)

    def test_the_page_carries_the_three_buttons_and_its_assets_load(self):
        html = self.get('').read().decode()
        for label in ('>Merge<', '>Send back<', '>Hold<', '<h1>Review</h1>'):
            self.assertIn(label, html)
        self.assertEqual(self.get('shot.png').read(), b'png')

    def test_a_url_without_the_token_is_not_served(self):
        for url in (f'http://localhost:{self.server.port}/', f'http://localhost:{self.server.port}/wrong/'):
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(url)
            self.assertEqual(cm.exception.code, 404)

    def test_files_outside_the_page_are_not_served(self):
        with self.assertRaises(urllib.error.HTTPError):
            self.get('../secret.txt')

    def test_a_click_reaches_the_handler_once(self):
        code, out = post(self.server.url + 'answer', {'choice': 'send-back', 'note': 'fix the title'})
        self.assertEqual((code, out['ok']), (200, True))
        self.assertEqual(self.got, [('send-back', 'fix the title')])
        code, out = post(self.server.url + 'answer', {'choice': 'merge'})
        self.assertEqual(code, 409)
        self.assertEqual(len(self.got), 1)

    def test_an_unknown_choice_is_refused(self):
        self.assertEqual(post(self.server.url + 'answer', {'choice': 'delete'})[0], 400)
        self.assertEqual(self.got, [])


class Thread(unittest.TestCase):
    """#556: comments on the page reach the worker, its reply shows back, and the page links to the worker."""
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / 'index.html').write_text('<html><body>x</body></html>')
        self.file = self.dir / 'thread.json'
        self.sent, self.opened = [], []

        def comment(anchor, text):
            self.sent.append((anchor, text))
            reviewserve.thread_add(self.file, 'owner', text, anchor)
            return {'ok': True}
        self.server = reviewserve.ReviewServer(self.dir, lambda c, n: {'ok': True}, thread=self.file, on_comment=comment,
                                               on_open=lambda: (self.opened.append(1) or {'ok': True, 'message': 'Opened in Orca.'}))
        self.t = threading.Thread(target=self.server.run, args=(20,), daemon=True)
        self.t.start()

    def tearDown(self):
        self.server.answered = True
        self.t.join(5)

    def test_the_page_has_the_worker_link_and_a_comment_box(self):
        html = urllib.request.urlopen(self.server.url).read().decode()
        for text in ('Open in Orca', 'owner-comment', 'Send comment'):
            self.assertIn(text, html)

    def test_a_comment_with_its_anchor_is_sent_and_listed(self):
        code, out = post(self.server.url + 'comment', {'anchor': 'graph 1 node pin', 'text': 'why a pin?'})
        self.assertEqual((code, out['ok']), (200, True))
        self.assertEqual(self.sent, [('graph 1 node pin', 'why a pin?')])
        self.assertEqual(out['thread'][0]['text'], 'why a pin?')

    def test_an_empty_comment_is_refused(self):
        self.assertEqual(post(self.server.url + 'comment', {'text': '  '})[0], 400)
        self.assertEqual(self.sent, [])

    def test_a_reply_shows_in_the_thread(self):
        reviewserve.thread_add(self.file, 'worker', 'because of X', '', 1)
        got = json.loads(urllib.request.urlopen(self.server.url + 'thread').read())
        self.assertEqual(got['thread'][0]['who'], 'worker')

    def test_the_worker_link_opens_the_worker(self):
        self.assertTrue(post(self.server.url + 'open-worker', {})[1]['ok'])
        self.assertEqual(self.opened, [1])


class Answer(Dispatch):
    PRIMARY = 'ctx_aaaaaaaaaaaa'

    def gate(self, head_arts=None):
        arts = {'pr': '12', 'review-page': '/tmp/page', **(head_arts or {})}
        return issue(step='merge-gate', labels=['approved:grill'], comments=[block([worker('build', 'build')], arts)])

    def answer(self, choice, head=HEAD1, note=''):
        return self.run_cli('review-answer', f'{REPO}#7', '--head', head, '--choice', choice, '--note', note)

    def test_merge_records_the_approval_and_merges_at_that_head(self):
        self.seed(self.gate(), prs={'12': pr()})
        done = self.answer('merge')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.calls('ship'), [['ship', 'merge', '12', '--commit', HEAD1, '--repo', REPO]])
        self.assertIn('approved:merge', self.labels())
        self.assertTrue(any('Approved merge by owner' in c['body'] for c in self.db()['issues'][0]['comments']))
        self.assertTrue(self.db()['issues'][0].get('closed'))

    def test_a_moved_head_is_refused_and_nothing_merges(self):
        self.seed(self.gate(), prs={'12': pr(head=HEAD2)})
        done = self.answer('merge', head=HEAD1)
        self.assertEqual(done.returncode, 1)
        self.assertIn('new commit', done.stdout)
        self.assertEqual(self.calls('ship'), [])
        self.assertNotIn('approved:merge', self.labels())

    def test_send_back_sends_the_note_to_the_primary_thread(self):
        self.seed(self.gate(), prs={'12': pr()})
        done = self.answer('send-back', note='the title is wrong')
        self.assertEqual(done.returncode, 0, done.stderr)
        send = self.calls('orca', 'orchestration', 'send')
        self.assertEqual(len(send), 1)
        self.assertIn('dispatch:ctx_aaaaaaaaaaaa', send[0])
        self.assertEqual(self.calls('ship'), [])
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
        self.run_cli('worker-done', f'{REPO}#7', '--role', 'build', '--pr', '12', '--review-page', self.built_page())
        again = self.run_cli('tick')
        self.assertEqual(self.actions(again)[0], {'task': f'{REPO}#7', 'action': 'move', 'to': 'verify'})

    def test_send_back_without_a_note_is_refused(self):
        self.seed(self.gate(), prs={'12': pr()})
        self.assertEqual(self.answer('send-back').returncode, 1)
        self.assertEqual(self.calls('orca', 'orchestration', 'send'), [])

    def test_hold_only_leaves_a_comment(self):
        self.seed(self.gate(), prs={'12': pr()})
        self.assertEqual(self.answer('hold').returncode, 0)
        self.assertIn('Hold', self.db()['issues'][0]['comments'][-1]['body'])
        self.assertEqual(self.calls('ship'), [])
        self.assertNotIn('approved:merge', self.labels())

    def test_a_task_past_the_gate_takes_no_answer(self):
        self.seed(issue(step='build', labels=['approved:grill']))
        self.assertEqual(self.answer('merge').returncode, 1)

    def test_send_back_carries_the_comments_as_the_note(self):
        self.seed(self.gate(), prs={'12': pr()})
        th = self.home / 'review-threads' / f'{REPO.replace("/", "__")}-7.json'
        reviewserve.thread_add(th, 'owner', 'rename the node', 'graph 1 node pin')
        self.assertEqual(self.answer('send-back').returncode, 0)     # no typed note: the comments are the note
        body = next((self.home / 'bounced').glob('*-sendback.md')).read_text()
        self.assertIn('[graph 1 node pin] rename the node', body)


class Open(Dispatch):
    def tearDown(self):
        for info in (self.home / 'review-serve').glob('*.json'):
            try:
                os.kill(json.loads(info.read_text())['pid'], signal.SIGTERM)
            except OSError:
                pass

    def test_a_page_with_an_index_opens_as_a_localhost_url_and_a_button_merges(self):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>x</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([], {'pr': '12', 'review-page': str(page)})]), prs={'12': pr()})
        done = self.run_cli('tick')
        self.assertEqual(done.returncode, 0, done.stderr)
        opened = self.calls('open')[0][-1]
        self.assertRegex(opened, r'^http://localhost:\d+/[\w-]+/$')
        self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
        self.assertEqual(urllib.request.urlopen(opened).status, 200)
        code, out = post(opened + 'answer', {'choice': 'merge'})
        self.assertEqual((code, out['ok']), (200, True), out)
        self.assertEqual(self.calls('ship'), [['ship', 'merge', '12', '--commit', HEAD1, '--repo', REPO]])

    def test_a_page_recorded_as_its_index_html_is_still_served_with_buttons(self):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>x</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([], {'pr': '12', 'review-page': str(page / 'index.html')})]), prs={'12': pr()})
        self.run_cli('tick')
        opened = self.calls('open')[0][-1]
        self.assertRegex(opened, r'^http://localhost:\d+/[\w-]+/$')
        self.assertIn('owner-answer', urllib.request.urlopen(opened).read().decode())

    def serve(self, tail=''):
        page = self.root / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>x</body></html>')
        self.seed(issue(step='merge-gate', labels=['approved:grill'],
                        comments=[block([worker('build', 'build')], {'pr': '12', 'review-page': str(page)})]), prs={'12': pr()})
        self.run_cli('tick')
        return self.calls('open')[0][-1]

    def test_a_comment_is_sent_to_the_primary_thread_and_its_reply_shows_on_the_page(self):
        url = self.serve()
        code, out = post(url + 'comment', {'anchor': 'hunk a.py', 'text': 'why?'})
        self.assertEqual((code, out['ok']), (200, True), out)
        send = [c for c in self.calls('orca', 'orchestration', 'send') if 'dispatch:ctx_aaaaaaaaaaaa' in c]
        self.assertEqual(len(send), 1)
        body = Path(send[0][send[0].index('--body-file') + 1]).read_text()
        self.assertIn('hunk a.py', body)
        self.assertIn('review-reply', body)
        done = self.run_cli('review-reply', f'{REPO}#7', '--to', '1', '--text', 'because')
        self.assertEqual(done.returncode, 0, done.stderr)
        thread = json.loads(urllib.request.urlopen(url + 'thread').read())['thread']
        self.assertEqual([(m['who'], m['text']) for m in thread], [('owner', 'why?'), ('worker', 'because')])

    def test_a_reply_from_a_worker_on_another_machine_shows_on_the_page(self):
        # acceptance test 4 Dec 2026: the VM worker's review-reply wrote the VM's thread file; the Mac's page never showed it
        url = self.serve()
        post(url + 'comment', {'anchor': '', 'text': 'why?'})
        vm = self.root / 'vm-home'
        vm.mkdir()
        done = self.run_cli('review-reply', f'{REPO}#7', '--to', '1', '--text', 'because', home=vm)
        self.assertEqual(done.returncode, 0, done.stderr)
        thread = json.loads(urllib.request.urlopen(url + 'thread').read())['thread']
        self.assertEqual([(m['who'], m['text'], m.get('reply_to')) for m in thread], [('owner', 'why?', None), ('worker', 'because', 1)])
        again = json.loads(urllib.request.urlopen(url + 'thread').read())['thread']
        self.assertEqual(len(again), 2)

    def test_the_worker_link_switches_to_its_terminal(self):
        url = self.serve()
        out = post(url + 'open-worker', {})[1]
        self.assertTrue(out['ok'], out)
        self.assertEqual(len(self.calls('orca', 'terminal', 'switch')), 1)

    def test_a_chat_worker_opens_its_worktree(self):
        # owner, 5 Dec 2026: Open in Orca did nothing for a chat worker, which is not a terminal
        url = self.serve()
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {'ctx_aaaaaaaaaaaa': {
            'liveness': 'live', 'stage': 'input_accepted', 'terminal': 'structworker_1',
            'workspace': 'repo1::/Users/x/Workspace/app/worktrees/app/app-7-build'}}}
        self.state_file.write_text(json.dumps(db))
        out = post(url + 'open-worker', {})[1]
        self.assertTrue(out['ok'], out)
        act = self.calls('orca', 'worktree', 'activate')
        self.assertEqual(len(act), 1)
        self.assertIn('path:/Users/x/Workspace/app/worktrees/app/app-7-build', act[0])

    def test_the_page_has_an_open_in_orca_button_that_raises_orca(self):
        url = self.serve()
        self.assertIn('Open in Orca', urllib.request.urlopen(url).read().decode())
        post(url + 'open-worker', {})
        if sys.platform == 'darwin':
            self.assertEqual(len(self.calls('open', '-a', 'Orca')), 1)


if __name__ == '__main__':
    unittest.main()
