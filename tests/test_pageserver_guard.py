"""The one page server (ADR 0046) answers only its own pages, and an answered page stays at its address (PR #953 review, round 1).

A POST here merges PRs and clicks on the owner's pages, so a form on any other web page in Chrome must not reach it (B1). A page leaves
the waiting list in the click's own request, and his comment after the answer, or the page's next poll, must still find it (B2)."""
import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

from dispatcher import grillpages, pageserver


class Served(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.god = Path(tmp.name) / 'god'
        self.god.mkdir()
        for mod, name, value in ((pageserver, 'GOD', self.god), (pageserver, 'INDEX', self.god / 'page-index.json'),
                                 (grillpages, 'SENDS', self.god / 'page-sends.json')):
            patcher = mock.patch.object(mod, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), pageserver.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def ask(self, method: str, path: str, headers=None, body: bytes = b''):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=10)
        c.request(method, path, body=body, headers={'Host': f'127.0.0.1:{self.port}', **(headers or {})})
        r = c.getresponse()
        return r.status, r.read()


class OnlyItsOwnPages(Served):
    def test_a_form_from_another_site_clicks_nothing(self):
        with mock.patch.object(pageserver, 'answer') as answer, mock.patch.object(grillpages, 'save_send') as save:
            code, _ = self.ask('POST', '/w/a/b/7/merge/send', {'Origin': 'https://evil.example', 'Sec-Fetch-Site': 'cross-site',
                                                               'Content-Type': 'text/plain'}, b'{"actions": [1]}')
            self.assertEqual(code, 403)
            code, _ = self.ask('POST', '/w/a/b/7/merge/send', {'Origin': 'null', 'Content-Type': 'text/plain'}, b'{"actions": [1]}')
            self.assertEqual(code, 403)
            answer.assert_not_called()
            save.assert_not_called()

    def test_a_page_of_its_own_still_posts(self):
        code, _ = self.ask('POST', '/w/a/b/7/merge/send', {'Origin': f'http://127.0.0.1:{self.port}', 'Sec-Fetch-Site': 'same-origin',
                                                           'Content-Type': 'application/json'}, b'{"actions": [1]}')
        self.assertNotEqual(code, 403)      # past the guard: nothing waits on a/b#7 here, so 404

    def test_another_host_name_is_refused(self):
        # DNS rebinding: a name the attacker owns, pointed at 127.0.0.1
        code, _ = self.ask('GET', '/', {'Host': f'evil.example:{self.port}'})
        self.assertEqual(code, 403)


class AnsweredPageStays(Served):
    def test_the_page_answers_after_it_leaves_the_waiting_list(self):
        session = self.god / 'sessions' / 's1'
        session.mkdir(parents=True)
        (session / 'state.json').write_text(json.dumps({'topic': 'Onboarding', 'questions': []}))
        waiting = {'items': [{'key': 'grill:a/b#7', 'task': 'a/b#7', 'url': 'http://localhost:8765/w/a/b/7/grill/', 'session': str(session)}]}
        (self.god / 'waiting.json').write_text(json.dumps(waiting))
        self.assertEqual(self.ask('GET', '/w/a/b/7/grill/state')[0], 200)
        (self.god / 'waiting.json').write_text(json.dumps({'items': []}))      # answered: the click's request dropped it
        code, body = self.ask('GET', '/w/a/b/7/grill/state')
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)['topic'], 'Onboarding')
        self.assertEqual(self.ask('GET', '/w/a/b/8/grill/state')[0], 404)     # a page never shown here is still nothing
        # his comment after the answer, saved while Orca was down, goes out with the minute loop
        (session / 'events.jsonl').write_text(json.dumps({'type': 'send', 'seq': 1, 'actions': [{'type': 'thread', 'text': 'one more'}]}) + '\n')
        with mock.patch.object(grillpages, '_deliver', return_value={'seq': 1, 'to': 'worker'}) as deliver:
            pageserver.deliver_all(log=lambda _: None)
        self.assertEqual([(c.args[0].path, c.args[1]) for c in deliver.call_args_list], [(str(session), 'a/b#7')])


if __name__ == '__main__':
    unittest.main()
