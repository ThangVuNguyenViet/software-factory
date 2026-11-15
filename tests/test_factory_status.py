"""bin/loop factory-status: one fresh read of every project's PRs, with its age. GitHub and AO are fakes; ghcache's real cache runs."""

import contextlib
import importlib.machinery
import importlib.util
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import ghcache


def load():
    loader = importlib.machinery.SourceFileLoader('factory_status', str(ROOT / 'libexec' / 'factory-status'))
    spec = importlib.util.spec_from_loader('factory_status', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


status = load()
OPEN_HEAD, MERGED_HEAD, OLD_HEAD = 'a' * 40, 'b' * 40, 'c' * 40
NOW = 1_800_000_000
PULLS = [
    {
        'number': 7,
        'title': 'open one',
        'html_url': 'u7',
        'state': 'open',
        'draft': False,
        'merged_at': None,
        'closed_at': None,
        'merge_commit_sha': 'x' * 40,
        'head': {'sha': OPEN_HEAD, 'ref': 'f7'},
        'base': {'ref': 'main'},
    },
    {
        'number': 6,
        'title': 'merged today',
        'html_url': 'u6',
        'state': 'closed',
        'draft': False,
        'merged_at': '2027-01-15T07:00:00Z',
        'closed_at': '2027-01-15T07:00:00Z',
        'merge_commit_sha': 'd' * 40,
        'head': {'sha': MERGED_HEAD, 'ref': 'f6'},
        'base': {'ref': 'main'},
    },
    {
        'number': 2,
        'title': 'merged long ago',
        'html_url': 'u2',
        'state': 'closed',
        'draft': False,
        'merged_at': '2020-01-01T00:00:00Z',
        'closed_at': '2020-01-01T00:00:00Z',
        'merge_commit_sha': 'e' * 40,
        'head': {'sha': OLD_HEAD, 'ref': 'f2'},
        'base': {'ref': 'main'},
    },
]
PULL7 = {
    'html_url': 'u7',
    'state': 'open',
    'merged': False,
    'draft': False,
    'mergeable': True,
    'mergeable_state': 'clean',
    'merge_commit_sha': None,
    'head': {'sha': OPEN_HEAD, 'ref': 'f7'},
    'base': {'ref': 'main'},
}
SESSIONS = {
    'data': [
        {'id': 'p-3', 'projectId': 'p', 'status': 'working', 'activity': 'active', 'prs': [{'number': 7}]},
        {'id': 'q-1', 'projectId': 'q', 'status': 'idle', 'prs': [{'number': 7}]},
    ]
}


def http(body, etag='"e1"'):
    return f'HTTP/2.0 200 OK\nEtag: {etag}\nX-Ratelimit-Remaining: 4000\nX-Ratelimit-Reset: 9999999999\n\n{json.dumps(body)}'


class Fakes:
    """`gh api -i PATH` answers like GitHub (304 on a matching ETag) and `ao ... --json` answers from SESSIONS; every call is kept."""

    def __init__(self):
        self.gh_calls, self.ao_calls = [], []

    def run(self, command, **kwargs):
        if command[0] == 'ao':
            self.ao_calls.append(command)
            if command[1:3] == ['project', 'ls']:
                return subprocess.CompletedProcess(command, 0, json.dumps({'projects': [{'id': 'p'}]}), '')
            if command[1:3] == ['project', 'get']:
                return subprocess.CompletedProcess(command, 0, json.dumps({'project': {'repo': 'git@github.com:o/r.git'}}), '')
            return subprocess.CompletedProcess(command, 0, json.dumps(SESSIONS), '')
        self.gh_calls.append(command)
        path = command[3]
        if 'If-None-Match: "e1"' in command:
            return subprocess.CompletedProcess(command, 1, '', 'gh: HTTP 304')
        body = (
            PULLS
            if 'pulls?' in path
            else PULL7
            if path.endswith('pulls/7')
            else {'statuses': []}
            if path.endswith('/status')
            else {'check_runs': [{'status': 'completed', 'conclusion': 'success'}]}
        )
        return subprocess.CompletedProcess(command, 0, http(body), '')


class FactoryStatus(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': tmp.name, 'AO': 'ao'}),):
            patch.start()
            self.addCleanup(patch.stop)
        self.fakes = Fakes()
        for target in (ghcache.subprocess, status.subprocess):
            patch = mock.patch.object(target, 'run', self.fakes.run)
            patch.start()
            self.addCleanup(patch.stop)
        self.clock = [NOW]

    def report(self):
        return status.collect(now=lambda: self.clock[0])

    def test_open_and_recent_rows_with_full_heads_state_checks_owner_and_fetch_time(self):
        self.clock[0] = status.parse_time('2027-01-15T08:00:00Z')
        rows = {row['number']: row for row in self.report()['rows']}
        self.assertEqual(sorted(rows), [6, 7])  # the 2020 merge is outside the last 24 h
        self.assertEqual(
            (rows[7]['head'], rows[7]['state'], rows[7]['merge_state'], rows[7]['checks']), (OPEN_HEAD, 'OPEN', 'CLEAN', 'SUCCESS')
        )
        self.assertEqual([s['id'] for s in rows[7]['sessions']], ['p-3'])  # q-1 owns #7 of another project
        self.assertEqual(
            (rows[6]['state'], rows[6]['merged_at'], rows[6]['merge_commit'], rows[6]['head']),
            ('MERGED', '2027-01-15T07:00:00Z', 'd' * 40, MERGED_HEAD),
        )
        self.assertEqual(rows[7]['fetched_at'], '2027-01-15T08:00:00Z')
        self.assertFalse(any(row['stale'] for row in rows.values()))

    def test_rest_only_one_list_call_per_repo_and_etags_on_the_next_read(self):
        self.clock[0] = status.parse_time('2027-01-15T08:00:00Z')
        self.report()
        self.assertTrue(all(call[:3] == ['gh', 'api', '-i'] and 'graphql' not in ' '.join(call) for call in self.fakes.gh_calls))
        self.assertEqual(sum('pulls?state=all' in call[3] for call in self.fakes.gh_calls), 1)
        first = len(self.fakes.gh_calls)
        self.clock[0] += 200
        self.report()
        again = self.fakes.gh_calls[first:]
        self.assertTrue(again and all('If-None-Match: "e1"' in call for call in again))

    def test_older_than_120_seconds_is_stale_and_the_table_says_so(self):
        self.clock[0] = status.parse_time('2027-01-15T08:00:00Z')
        report = self.report()
        aged = status.finish({**report['rows'][0], 'fetched_at': self.clock[0] - 121, 'stale_source': False}, self.clock[0])
        self.assertTrue(aged['stale'])
        report['rows'][0] = aged
        self.assertIn('STALE', status.table(report))
        self.assertNotIn('ready', status.table(report).lower())

    def test_below_the_quota_floor_the_cached_answer_comes_back_stale(self):
        self.clock[0] = status.parse_time('2027-01-15T08:00:00Z')
        self.report()
        Path(os.environ['SHIP_LEDGER_DIR'], 'gh-cache', 'o__r.rate.json').write_text(json.dumps({'remaining': 3, 'reset': 9_999_999_999}))
        self.clock[0] += 60
        report = status.collect(now=lambda: self.clock[0])
        self.assertTrue(all(row['stale'] for row in report['rows']))

    def test_each_run_leaves_its_answer_for_the_orchestrators_report_filter(self):
        self.clock[0] = status.parse_time('2027-01-15T08:00:00Z')
        answer = self.report()
        with mock.patch.object(status, 'collect', lambda *a, **k: answer), contextlib.redirect_stdout(io.StringIO()):
            status.main(['--json'])
        saved = json.loads((Path(os.environ['SHIP_LEDGER_DIR']) / 'factory-status.json').read_text())
        self.assertEqual(sorted(row['number'] for row in saved['rows']), [6, 7])
        self.assertEqual(saved['stale_after_seconds'], 120)

    def test_one_quota_floor_constant_is_shared_with_ghcache(self):
        self.assertIs(status.ghcache, ghcache)
        self.assertNotIn('RATE_FLOOR =', (ROOT / 'libexec' / 'factory-status').read_text())


if __name__ == '__main__':
    unittest.main()
