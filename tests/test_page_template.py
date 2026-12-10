"""Two page styles and no other (owner, 10 Dec 2026: "Keep one grill-with-ui page style and the one review page style only. Stop
inventing new page templates"). Every owner decision the one page server shows is grill-with-ui's own page; only a PR merge carries
the review page (the PR's review artifact with Merge / Send back / Hold). Driven through the page server's HTTP routes."""
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dispatcher import askpage, core, grillpages, pageserver  # noqa: E402

GRILL_PAGE = grillpages.SKILL / 'page.html'
ASK_KINDS = ('ask', 'worker', 'gate', 'stopped', 'stuck', 'loop', 'merge-failed', 'unreviewed')
MERGE_OPTIONS = ['Merge', 'Send back', 'Hold']


@unittest.skipUnless(GRILL_PAGE.exists(), 'grill-with-ui is not installed on this machine')
class OnePageStyle(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.god = self.root / 'god'
        self.god.mkdir()
        self.staging = self.root / 'review-staging'
        for name, value in (('GOD', self.god), ('CORE_PAGES', self.god / 'core-pages'), ('STAGING', self.staging)):
            patcher = mock.patch.object(pageserver, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.tasks = {}
        patcher = mock.patch.object(pageserver, 'find', lambda repo, n: self.tasks.get(f'{repo}#{n}'))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.answers = []
        patcher = mock.patch.object(pageserver, 'answer', lambda repo, n, gate, head='', note='': self.answers.append(
            (f'{repo}#{n}', gate, head, note)) or 'Saved.')
        patcher.start()
        self.addCleanup(patcher.stop)
        server = ThreadingHTTPServer(('127.0.0.1', 0), pageserver.Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.base = f'http://127.0.0.1:{server.server_address[1]}'

    def get(self, path: str) -> tuple:
        try:
            with urllib.request.urlopen(self.base + path, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def post(self, path: str, body: dict) -> tuple:
        req = urllib.request.Request(self.base + path, data=json.dumps(body).encode(), method='POST',
                                     headers={'content-type': 'application/json'})
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()

    def assert_grill_page(self, path: str) -> dict:
        """The page at `path` is grill-with-ui's page.html; returns the decision it shows (its state)."""
        code, body = self.get(path)
        self.assertEqual(code, 200, path)
        self.assertIn('<div id="banner"></div>', body, f'{path} is not grill-with-ui\'s page')
        self.assertNotIn('<form', body)
        code, state = self.get(path + 'state')
        self.assertEqual(code, 200, path)
        return json.loads(state)

    def labels(self, state: dict) -> list:
        return [o['text'].split('**')[1] for o in state['questions'][0]['options']]

    def core_task(self, n: int, state: str, **kw) -> core.Task:
        task = core.Task(repo='o/r', number=n, title=f'Task {n}', state=state, **kw)
        self.tasks[task.id] = task
        return task

    def test_every_one_question_kind_is_a_grill_page_without_a_merge(self):
        for kind in ASK_KINDS:
            with self.subTest(kind=kind):
                ask = askpage.create(self.god, f'{kind}:o/r#1', kind, f'What now for {kind}?',
                                     [{'label': 'Go', 'detail': 'build it'}, {'label': 'Change', 'detail': 'say what'}], 'Why now.', 'o/r#1')
                state = self.assert_grill_page(f'/ask/{ask["id"]}/')
                self.assertEqual(state['questions'][0]['title'], f'What now for {kind}?')
                self.assertNotEqual(self.labels(state), MERGE_OPTIONS)

    def test_the_spec_gate_is_a_grill_page_and_its_answer_reaches_the_task(self):
        spec = self.root / 'spec' / 'design.html'
        spec.parent.mkdir()
        spec.write_text('<h1>The spec</h1>')
        self.core_task(2, 'waiting-spec', page=str(spec))
        state = self.assert_grill_page('/t/o/r/2/')
        self.assertEqual(self.labels(state), ['Approve spec', 'Change'])
        self.assertEqual(self.get('/f/o/r/2/design.html'), (200, '<h1>The spec</h1>'))
        code, _ = self.post('/t/o/r/2/send', {'actions': [{'q': 'q1', 'type': 'thread', 'text': 'Name the table'},
                                                          {'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'B'}]})
        self.assertEqual(code, 200)
        self.assertEqual(self.answers, [('o/r#2', 'change', '', 'Name the table')])

    def test_only_a_merge_carries_the_review_page(self):
        review = self.staging / 'r-pr-5'
        review.mkdir(parents=True)
        (review / 'index.html').write_text('<html><body><h1>PR 5 review artifact</h1></body></html>')
        self.core_task(3, 'waiting-merge', pr=5, head='a' * 40)
        state = self.assert_grill_page('/t/o/r/3/')
        self.assertEqual(self.labels(state), MERGE_OPTIONS)
        code, body = self.get('/t/o/r/3/review/index.html')
        self.assertEqual(code, 200)
        self.assertIn('PR 5 review artifact', body)
        self.post('/t/o/r/3/send', {'actions': [{'q': 'q1', 'type': 'answer', 'kind': 'option', 'option': 'A'}]})
        self.assertEqual(self.answers, [('o/r#3', 'merge', 'a' * 40, '')])

    def test_no_route_answers_outside_a_page(self):
        self.core_task(4, 'waiting-merge', pr=6, head='b' * 40)
        self.assertEqual(self.post('/a/o/r/4', {})[0], 404)
        self.assertEqual(self.post('/backlog/merge', {})[0], 404)
        self.assertEqual(self.answers, [])


if __name__ == '__main__':
    unittest.main()
