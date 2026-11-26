"""Comments on a review page reach the PR's builder as data (pane/page_comments.py, fix 7): the page posts {page, token, anchor,
quote, text} to a 127.0.0.1 server, which checks the token against the page's sidecar, logs the comment and types it into the
builder's tab (runpane panels submit), else posts it on the to-do (runpane todos comment)."""

import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import page_comments

FAKE = """#!/usr/bin/env python3
import json, os, sys
log = os.environ['FAKE_LOG']
args = sys.argv[1:]
stdin = sys.stdin.read() if '--input-file' in args else ''
open(log, 'a').write(json.dumps({'args': args, 'stdin': stdin}) + '\\n')
if args[:2] == ['profiles', 'runs']:
    print(json.dumps({'runs': json.loads(os.environ.get('FAKE_RUNS', '[]'))}))
elif args[:2] == ['panels', 'submit']:
    print(json.dumps({'ok': os.environ.get('FAKE_SUBMIT') != 'fail'}))
    sys.exit(0 if os.environ.get('FAKE_SUBMIT') != 'fail' else 1)
else:
    print(json.dumps({'ok': True}))
"""


class PageComments(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        fake = self.root / 'runpane'
        fake.write_text(FAKE)
        fake.chmod(0o755)
        self.log = self.root / 'calls.jsonl'
        self.env = {'PANE_RUNPANE_BIN': str(fake), 'FAKE_LOG': str(self.log), 'FAKE_RUNS': json.dumps(self.runs())}
        for key, value in self.env.items():
            os.environ[key] = value
            self.addCleanup(os.environ.pop, key, None)
        self.scratch = self.root / 'scratch'
        self.page = self.root / 'review.html'
        self.page.write_text('<html></html>')
        self.token = page_comments.attach(self.page, pr=10, head='a' * 40, worktree=self.root, scratch=self.scratch, todo='T-7', pane='p-1')

    def runs(self, pane='p-1', state='running'):
        history = [
            {'step': 'build', 'panelId': 'build-1'},
            {'step': 'review', 'panelId': 'review-1'},
            {'step': 'build', 'panelId': 'build-2'},
        ]
        return [{'paneId': pane, 'state': state, 'updatedAt': '2026-11-26T00:00:00Z', 'history': history}]

    def calls(self):
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_a_comment_reaches_the_latest_builder_tab_as_data(self):
        said = page_comments.comment_and_forward(str(self.page), self.token, 'pr-10-graph-1', 'Export', 'Export belongs on Shops')
        self.assertEqual(said, 'Sent to the builder.')
        submit = next(c for c in self.calls() if c['args'][:2] == ['panels', 'submit'])
        self.assertEqual(submit['args'][submit['args'].index('--panel') + 1], 'build-2')
        self.assertIn('--no-expect-report', submit['args'])
        self.assertIn('--as-file-pointer', submit['args'])
        data = json.loads(submit['stdin'].split('page-comment: ', 1)[1].splitlines()[0])
        self.assertEqual(
            data, {'pr': 10, 'head': 'a' * 40, 'anchor': 'pr-10-graph-1', 'quote': 'Export', 'text': 'Export belongs on Shops'}
        )
        (logged,) = page_comments.pending(self.scratch)
        self.assertEqual((logged['anchor'], logged['text']), ('pr-10-graph-1', 'Export belongs on Shops'))

    def test_with_no_live_builder_the_comment_goes_to_the_todo(self):
        os.environ['FAKE_RUNS'] = json.dumps(self.runs(state='ended'))
        said = page_comments.comment_and_forward(str(self.page), self.token, 'pr-10', '', 'Ship it after the copy fix')
        self.assertEqual(said, 'Sent to T-7.')
        todo = next(c for c in self.calls() if c['args'][:2] == ['todos', 'comment'])
        self.assertEqual(todo['args'][2], 'T-7')
        self.assertIn('page-comment: {"pr": 10', todo['args'][3])

    def test_a_failed_submit_falls_back_to_the_todo(self):
        os.environ['FAKE_SUBMIT'] = 'fail'
        self.addCleanup(os.environ.pop, 'FAKE_SUBMIT', None)
        self.assertEqual(page_comments.comment_and_forward(str(self.page), self.token, 'pr-10', '', 'x'), 'Sent to T-7.')

    def test_a_wrong_token_or_a_page_without_a_sidecar_is_refused_and_nothing_is_sent(self):
        with self.assertRaisesRegex(page_comments.Refused, 'older than the one on disk'):
            page_comments.comment_and_forward(str(self.page), 'stolen', 'pr-10', '', 'x')
        other = self.root / 'other.html'
        other.write_text('')
        with self.assertRaisesRegex(page_comments.Refused, 'takes no comments'):
            page_comments.comment_and_forward(str(other), self.token, 'pr-10', '', 'x')
        self.assertEqual(self.calls(), [])
        self.assertEqual(page_comments.pending(self.scratch), [])

    def test_a_comment_needs_a_section_and_text_within_the_limit(self):
        for anchor, text, why in (('', 'x', 'section'), ('a b', 'x', 'section'), ('pr-10', '  ', 'Write the comment'),
                                  ('pr-10', 'x' * 2001, 'at most 2000')):  # fmt: skip
            with self.subTest(anchor=anchor), self.assertRaisesRegex(page_comments.Refused, why):
                page_comments.record(str(self.page), self.token, anchor, '', text)

    def test_a_rebuilt_page_invalidates_the_old_token(self):
        page_comments.attach(self.page, pr=10, head='b' * 40, worktree=self.root, scratch=self.scratch)
        with self.assertRaises(page_comments.Refused):
            page_comments.record(str(self.page), self.token, 'pr-10', '', 'x')

    def test_a_comment_pasted_into_a_card_reply_is_read_back_as_data(self):
        text = 'Looks close.\n[page comment] #pr-10-screens on "Save": Save sits below the fold\n[page comment] #pr-10: tighten copy'
        self.assertEqual(page_comments.parse(text), [
            {'anchor': 'pr-10-screens', 'quote': 'Save', 'text': 'Save sits below the fold'},
            {'anchor': 'pr-10', 'quote': '', 'text': 'tighten copy'},
        ])  # fmt: skip

    def test_the_widget_carries_the_token_and_cannot_break_out_of_its_script(self):
        html = page_comments.widget(self.token, self.root / 'x</script>.html')
        self.assertIn(self.token, html)
        self.assertEqual(html.count('</script>'), 2)
        self.assertIn('[page comment] #', html, 'the no-server copy has the shape parse() reads')

    def test_the_server_takes_a_post_from_a_file_page(self):
        server = page_comments.server(0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)
        port = server.server_address[1]
        body = json.dumps({'page': str(self.page), 'token': self.token, 'anchor': 'pr-10-finding-1', 'quote': '', 'text': 'Smaller please'})
        request = urllib.request.Request(f'http://127.0.0.1:{port}/comment', data=body.encode(), headers={'Content-Type': 'text/plain'})
        with urllib.request.urlopen(request, timeout=10) as answer:
            self.assertEqual(answer.headers['Access-Control-Allow-Origin'], '*')
            self.assertEqual(json.loads(answer.read()), {'ok': True, 'text': 'Sent to the builder.'})
        bad = urllib.request.Request(f'http://127.0.0.1:{port}/comment', data=b'{"page": 1}')
        with self.assertRaises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(bad, timeout=10)
        self.assertEqual(refused.exception.code, 400)


if __name__ == '__main__':
    unittest.main()
