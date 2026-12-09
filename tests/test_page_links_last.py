"""A Needs-you link outlives its page's server (owner, 9 Dec 2026: "all five item page links are dead", items 364-370 linked
127.0.0.1 ports nothing listened on). The item links the dispatcher's ask server, which serves the page again when its server stopped."""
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
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dispatcher import askpage, needsyou, reviewsession  # noqa: E402

HEAD = 'a' * 40


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Links(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name) / 'god'
        self.state.mkdir()
        os.environ['GRILL_SESSIONS'] = str(Path(tmp.name) / 'grill-sessions')
        self.addCleanup(os.environ.pop, 'GRILL_SESSIONS', None)
        page = Path(tmp.name) / 'page'
        page.mkdir()
        (page / 'index.html').write_text('<html><body>review</body></html>')
        self.task = SimpleNamespace(repo='a/b', number=7, title='Add export', artifacts={'pr': '12'})
        self.session = reviewsession.create(self.state, self.task, page, HEAD)
        (self.state / 'ask-server.json').write_text(json.dumps({'url': 'http://localhost:9/tok/'}))

    def test_a_review_page_on_needs_you_links_the_ask_server_not_its_port(self):
        reviewsession.announce(self.state, self.task, 'http://127.0.0.1:54586/', HEAD, Path('p'), self.session)
        askpage.write_waiting(self.state, [{'key': 'merge:a/b#7', 'task': 'a/b#7', 'title': 'Add export', 'url': 'http://127.0.0.1:54586/',
                                            'what': 'review and merge'}])
        with mock.patch.object(reviewsession.proc, 'alive', return_value=True):
            ops = needsyou.plan(self.state)
        self.assertEqual(ops[0]['url'], f'http://localhost:9/tok/page/r/{self.session.name}')

    def test_a_page_on_another_machine_keeps_its_own_url(self):
        askpage.write_waiting(self.state, [{'key': 'grill:a/b#8', 'task': 'a/b#8', 'title': 'x', 'url': 'http://127.0.0.1:35469/',
                                            'what': 'the design session', 'session': '/home/azuraith/.grill-with-ui/sessions/p/1'}])
        self.assertEqual(needsyou.plan(self.state)[0]['url'], 'http://127.0.0.1:35469/')

    def test_a_path_outside_the_page_roots_is_refused(self):
        self.assertIsNone(reviewsession.resolve(self.state, 'r/../../etc'))
        self.assertIsNone(reviewsession.resolve(self.state, 'x/' + self.session.name))
        self.assertEqual(reviewsession.resolve(self.state, 'r/' + self.session.name), Path(os.path.realpath(self.session)))

    def test_a_revived_page_is_not_reaped_by_the_next_tick(self):
        with mock.patch.object(reviewsession, 'serves', return_value=None), \
                mock.patch.object(reviewsession, 'start_server', return_value={'url': 'http://127.0.0.1:5/'}):
            reviewsession.revive(self.session, now=1000.0)
        (self.session / 'server.json').write_text(json.dumps({'url': 'http://127.0.0.1:5/', 'pid': 4242}))
        with mock.patch.object(reviewsession, 'serves', return_value=4242), mock.patch.object(reviewsession.os, 'kill') as kill:
            self.assertEqual(reviewsession.reap(self.state, set(), now=1060.0), [])
            self.assertEqual(reviewsession.reap(self.state, set(), now=1000.0 + reviewsession.REVIVE_KEEP + 1), [str(self.session)])
            kill.assert_called_once_with(4242, 15)

    def test_a_page_an_open_item_links_is_never_reaped(self):
        """Owner, 9 Dec 2026: "making sure that there is no one sweeping an on going in progress server"."""
        (self.session / 'server.json').write_text(json.dumps({'url': 'http://127.0.0.1:5/', 'pid': 4242}))
        with mock.patch.object(reviewsession, 'serves', return_value=4242), mock.patch.object(reviewsession.os, 'kill') as kill:
            self.assertEqual(reviewsession.reap(self.state, set(), now=10 ** 10, linked={5}), [])
            self.assertEqual(reviewsession.reap(self.state, set(), now=10 ** 10, linked={'*'}), [])
            kill.assert_not_called()
            self.assertEqual(reviewsession.reap(self.state, set(), now=10 ** 10, linked={6}), [str(self.session)])

    def test_the_linked_ports_are_read_from_open_items_and_unknown_means_all(self):
        items = {'result': {'items': [{'status': 'needs_you', 'question': 'Open in Chrome: http://localhost:40603/'},
                                      {'status': 'done', 'question': 'Open in Chrome: http://127.0.0.1:7/'}]}}
        ok = SimpleNamespace(stdout=json.dumps(items))
        with mock.patch('subprocess.run', return_value=ok):
            self.assertEqual(reviewsession.linked_ports(), {40603})
        with mock.patch('subprocess.run', side_effect=OSError('no orca')):
            self.assertEqual(reviewsession.linked_ports(), {'*'})

    def test_the_link_serves_a_stopped_page_again(self):
        """End to end with the real grill-with-ui server: nothing serves the session, the link brings it up and redirects to it."""
        if not (reviewsession.grill_home() / 'server.mjs').exists():
            self.skipTest('grill-with-ui is not installed')
        server = askpage.AskServer(self.state, lambda i, l, t: {'ok': True})
        threading.Thread(target=lambda: server.httpd.serve_forever(poll_interval=0.1), daemon=True).start()
        self.addCleanup(server.httpd.server_close)
        self.addCleanup(server.httpd.shutdown)
        self.assertIsNone(reviewsession.serves(self.session))
        opener = urllib.request.build_opener(NoRedirect)
        with self.assertRaises(urllib.error.HTTPError) as got:
            opener.open(f'{server.url}page/r/{self.session.name}')
        self.assertEqual(got.exception.code, 302)
        to = got.exception.headers['location']
        pid = reviewsession.serves(self.session)
        self.addCleanup(lambda: pid and os.kill(pid, signal.SIGTERM))
        self.assertTrue(pid)
        self.assertEqual(urllib.request.urlopen(to, timeout=5).status, 200)
        with self.assertRaises(urllib.error.HTTPError) as missing:
            opener.open(f'{server.url}page/r/nothing-here')
        self.assertEqual(missing.exception.code, 404)


if __name__ == '__main__':
    unittest.main()
