"""bin/loop merge-events: the last merges per project with bin/loop merge-watch's receipt fields; no receipt or a slow one is marked."""

import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import ledger


def load(name, path):
    loader = importlib.machinery.SourceFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


events = load('merge_events', ROOT / 'libexec' / 'merge-events')
watch = events.watch
REPO = 'ThangVuNguyenViet/software-factory'


def pull(number, merged_at, sha):
    return {'number': number, 'merged_at': merged_at, 'head': {'ref': f'b{number}', 'sha': sha}}


CLOSED = [
    pull(3, '2026-11-12T09:00:00Z', 'c' * 40),
    pull(2, '2026-11-12T08:00:00Z', 'b' * 40),
    pull(1, '2026-11-12T07:00:00Z', 'a' * 40),
    {'number': 9, 'merged_at': None, 'head': {'ref': 'x', 'sha': 'd' * 40}},  # closed without merging
]


class MergeEvents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.calls = []

    def reader(self):
        def request(path, etag=None):
            self.calls.append((path, etag))
            if etag == '"e1"':
                return 304, {}, ''
            return 200, {'etag': '"e1"'}, json.dumps(CLOSED)

        reader = watch.Reader(request=request)
        reader.cache_path = watch.state_dir() / 'etags-events.json'
        return reader

    def receipts(self):
        return [
            {'key': watch.receipt_key(REPO, 3, 'c' * 40), 'detected_at': '2026-11-12T09:00:05Z', 'latency_s': 5.0,
             'delivered_to': [{'session': 'software-factory-43', 'ok': True}, {'session': 'software-factory-5', 'ok': False}]},
            {'key': watch.receipt_key(REPO, 2, 'b' * 40), 'detected_at': '2026-11-12T08:02:00Z', 'latency_s': 120.0, 'delivered_to': []},
        ]  # fmt: skip

    def test_each_merge_shows_its_receipt_and_the_gaps_are_marked(self):
        ledger.claim(REPO, 3, 'c' * 40, 'merge-button')
        ledger.finish(REPO, 3, 'c' * 40, {'verdict': 'seen'})
        found, errors = events.rows(self.reader(), {REPO: 'software-factory'}, 20, self.receipts())
        self.assertEqual(errors, [])
        self.assertEqual([(r['pr'], r['flag']) for r in found], [(3, ''), (2, 'SLOW'), (1, 'NO RECEIPT')])
        first = found[0]
        self.assertEqual((first['handled_by'], first['settled'], first['latency_s']), ('merge-button', True, 5.0))
        self.assertEqual(first['delivered_to'], ['software-factory-43'])  # only deliveries AO accepted
        text = events.table(found)
        self.assertIn('11-12 16:00:00', text)  # Asia/Saigon
        self.assertIn('NO RECEIPT', text)

    def test_the_count_is_per_project_and_a_second_read_sends_the_etag(self):
        reader = self.reader()
        found, _ = events.rows(reader, {REPO: 'software-factory'}, 2, [])
        self.assertEqual([r['pr'] for r in found], [3, 2])
        events.rows(reader, {REPO: 'software-factory'}, 2, [])
        self.assertEqual([etag for _, etag in self.calls], [None, '"e1"'])


if __name__ == '__main__':
    unittest.main()
