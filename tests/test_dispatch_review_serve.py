"""#553: the review page is served on localhost with Merge, Send back and Hold buttons (ADR 0021). A click records the owner's answer;
Merge goes through the dispatcher's own merge at the head the page was built for, no model call."""
import json
import os
import signal
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from dispatcher import reviewserve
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
        opened = self.calls('open')[0][1]
        self.assertRegex(opened, r'^http://localhost:\d+/[\w-]+/$')
        self.run_cli('tick')
        self.assertEqual(len(self.calls('open')), 1)
        self.assertEqual(urllib.request.urlopen(opened).status, 200)
        code, out = post(opened + 'answer', {'choice': 'merge'})
        self.assertEqual((code, out['ok']), (200, True), out)
        self.assertEqual(self.calls('ship'), [['ship', 'merge', '12', '--commit', HEAD1, '--repo', REPO]])


if __name__ == '__main__':
    unittest.main()
