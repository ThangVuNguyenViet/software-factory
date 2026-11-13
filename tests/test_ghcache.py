"""The shared GitHub reader: a burst of waiters makes one request, ETags turn repeats into free 304s, the quota floor stops asking,
and failures back off. GitHub is a fake `gh` that counts its calls."""

import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import ghcache

HEAD = 'a' * 40
PULL = {
    'html_url': 'https://github.com/o/r/pull/7',
    'state': 'open',
    'merged': False,
    'draft': False,
    'mergeable': True,
    'mergeable_state': 'clean',
    'merge_commit_sha': None,
    'head': {'sha': HEAD, 'ref': 'feature'},
    'base': {'ref': 'main'},
}
STATUS = {'statuses': []}
CHECKS = {'check_runs': [{'status': 'completed', 'conclusion': 'success'}]}


def response(status, body, etag='"e1"', remaining=4000, reset=9_999_999_999, extra=''):
    reason = {200: 'OK', 304: 'Not Modified', 403: 'Forbidden', 502: 'Bad Gateway'}[status]
    headers = f'HTTP/2.0 {status} {reason}\nEtag: {etag}\nX-Ratelimit-Remaining: {remaining}\nX-Ratelimit-Reset: {reset}\n{extra}'
    return f'{headers}\n{json.dumps(body) if body is not None else ""}'


class FakeGh:
    """Answers `gh api -i <path>` like GitHub: 200 with an ETag, 304 when If-None-Match matches. Counts every call per path."""

    def __init__(self, remaining=4000):
        self.calls, self.remaining, self.lock = [], remaining, threading.Lock()
        self.bodies = {'pulls/7': PULL, '/status': STATUS, '/check-runs': CHECKS}

    def body_for(self, path):
        return next(body for key, body in self.bodies.items() if key in path)

    def __call__(self, command, **kwargs):
        with self.lock:
            self.calls.append(command)
        path = command[3]
        if '-H' in command and command[command.index('-H') + 1] == 'If-None-Match: "e1"':
            return subprocess.CompletedProcess(command, 1, response(304, None, remaining=self.remaining), 'gh: HTTP 304')
        return subprocess.CompletedProcess(command, 0, response(200, self.body_for(path), remaining=self.remaining), '')


class Reader(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name})
        env.start()
        self.addCleanup(env.stop)
        self.gh = FakeGh()
        patched = mock.patch.object(ghcache.subprocess, 'run', self.gh)
        patched.start()
        self.addCleanup(patched.stop)

    def test_the_answer_is_what_the_merge_code_reads(self):
        pull = ghcache.pull_state_or_raise('o/r', 7)
        self.assertEqual(
            (pull['state'], pull['headRefOid'], pull['mergeStateStatus'], pull['ci'], pull['stale']),
            ('OPEN', HEAD, 'CLEAN', 'SUCCESS', False),
        )
        self.assertTrue(all(call[:3] == ['gh', 'api', '-i'] for call in self.gh.calls))
        self.assertFalse(any('graphql' in ' '.join(call) for call in self.gh.calls))

    def test_a_burst_of_waiters_makes_one_round_of_requests_not_n(self):
        start, answers = threading.Barrier(20), []

        def waiter():
            start.wait()
            answers.append(ghcache.pull_state_or_raise('o/r', 7, max_age=60)['headRefOid'])

        threads = [threading.Thread(target=waiter) for _ in range(20)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(answers, [HEAD] * 20)
        self.assertEqual(len(self.gh.calls), 3)  # pull, status, check runs: once, for all twenty

    def test_after_max_age_it_asks_again_with_the_etag_and_github_says_304(self):
        clock = [0]
        ghcache.pull_state_or_raise('o/r', 7, max_age=15, now=lambda: clock[0])
        self.assertEqual(len(self.gh.calls), 3)
        clock[0] = 10
        ghcache.pull_state_or_raise('o/r', 7, max_age=15, now=lambda: clock[0])
        self.assertEqual(len(self.gh.calls), 3)  # younger than max_age: no request at all
        clock[0] = 100
        again = ghcache.pull_state_or_raise('o/r', 7, max_age=15, now=lambda: clock[0])
        self.assertEqual(again['headRefOid'], HEAD)
        conditional = self.gh.calls[3:]
        self.assertEqual(len(conditional), 3)
        self.assertTrue(all('If-None-Match: "e1"' in call for call in conditional))

    def test_below_the_quota_floor_it_stops_asking_and_returns_the_last_answer_marked_stale(self):
        ghcache.pull_state_or_raise('o/r', 7, max_age=0)
        self.gh.remaining = 10
        ghcache.pull_state_or_raise('o/r', 7, max_age=0)  # learns the quota is low
        asked = len(self.gh.calls)
        stale = ghcache.pull_state_or_raise('o/r', 7, max_age=0)
        self.assertTrue(stale['stale'])
        self.assertEqual(len(self.gh.calls), asked)

    def test_below_the_floor_with_nothing_cached_it_says_when_the_quota_resets(self):
        (Path(self.tmp.name) / 'gh-cache').mkdir()
        (Path(self.tmp.name) / 'gh-cache' / 'o__r.rate.json').write_text(json.dumps({'remaining': 3, 'reset': 9_999_999_999}))
        with self.assertRaises(ghcache.RateLimited):
            ghcache.pull_state_or_raise('o/r', 8)
        self.assertEqual(self.gh.calls, [])

    def test_a_failing_github_is_retried_with_growing_waits(self):
        waits, answers = (
            [],
            iter(
                [
                    subprocess.CompletedProcess([], 1, response(502, {'message': 'bad'}), ''),
                    subprocess.CompletedProcess([], 1, response(502, {'message': 'bad'}), ''),
                    subprocess.CompletedProcess([], 0, response(200, PULL), ''),
                ]
            ),
        )
        status, _, _ = ghcache.request('repos/o/r/pulls/7', run=lambda *a, **k: next(answers), sleep=waits.append)
        self.assertEqual(status, 200)
        self.assertEqual(len(waits), 2)
        self.assertLess(waits[0], waits[1])

    def test_retry_after_is_honoured(self):
        waits, answers = (
            [],
            iter(
                [
                    subprocess.CompletedProcess([], 1, response(403, {'message': 'secondary'}, extra='Retry-After: 7\n'), ''),
                    subprocess.CompletedProcess([], 0, response(200, PULL), ''),
                ]
            ),
        )
        ghcache.request('repos/o/r/pulls/7', run=lambda *a, **k: next(answers), sleep=waits.append)
        self.assertEqual(waits, [7.0])

    def test_a_hung_gh_times_out_and_is_retried_so_the_repo_lock_is_not_held_forever(self):
        seen, waits = [], []

        def run(command, **kwargs):
            seen.append(kwargs.get('timeout'))
            if len(seen) == 1:
                raise subprocess.TimeoutExpired(command, kwargs['timeout'])
            return subprocess.CompletedProcess(command, 0, response(200, PULL), '')

        status, _, _ = ghcache.request('repos/o/r/pulls/7', run=run, sleep=waits.append)
        self.assertEqual(status, 200)
        self.assertEqual(seen, [ghcache.REQUEST_TIMEOUT] * 2)
        self.assertEqual(len(waits), 1)

    def test_ci_is_failing_pending_success_or_none(self):
        self.assertEqual(ghcache.ci_summary({'statuses': []}, {'check_runs': []}), 'NONE')
        self.assertEqual(ghcache.ci_summary({'statuses': [{'state': 'pending'}]}, CHECKS), 'PENDING')
        self.assertEqual(ghcache.ci_summary(STATUS, {'check_runs': [{'status': 'completed', 'conclusion': 'failure'}]}), 'FAILURE')
        self.assertEqual(ghcache.ci_summary(STATUS, CHECKS), 'SUCCESS')

    def test_a_job_github_never_started_is_not_run_never_failure(self):
        refused = {
            'id': 9,
            'status': 'completed',
            'conclusion': 'failure',
            'app': {'slug': 'github-actions'},
            'output': {'annotations_count': 1},
        }
        billing = {9: [{'message': 'recent account payments have failed or your spending limit needs to be increased'}]}
        self.assertEqual(ghcache.ci_summary(STATUS, {'check_runs': [refused]}, billing), 'NOT_RUN')
        self.assertEqual(ghcache.ci_summary(STATUS, {'check_runs': [refused, *CHECKS['check_runs']]}, billing), 'SUCCESS')
        self.assertEqual(ghcache.ci_summary(STATUS, {'check_runs': [{'status': 'completed', 'conclusion': 'startup_failure'}]}), 'NOT_RUN')


if __name__ == '__main__':
    unittest.main()


class PagedLists(unittest.TestCase):
    """get_all: every page of a REST list, revalidated with ETags; what the ticket loop's issue sweep reads instead of GraphQL."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': self.tmp.name, 'GH_LIST_MAX_AGE': '0'})
        env.start()
        self.addCleanup(env.stop)
        self.calls, self.remaining = [], 4000
        patched = mock.patch.object(ghcache.subprocess, 'run', self.fake)
        patched.start()
        self.addCleanup(patched.stop)

    def fake(self, command, **kwargs):
        self.calls.append(command)
        path = command[3]
        etag = f'"{path}"'
        if '-H' in command and command[command.index('-H') + 1] == f'If-None-Match: {etag}':
            return subprocess.CompletedProcess(command, 1, response(304, None, remaining=self.remaining), 'gh: HTTP 304')
        page = 2 if 'page=2' in path else 1
        link = '' if page == 2 else 'Link: <https://api.github.com/repos/o/r/issues?state=open&per_page=1&page=2>; rel="next"\n'
        return subprocess.CompletedProcess(
            command, 0, response(200, [{'number': page}], etag=etag, remaining=self.remaining, extra=link), ''
        )

    def test_every_page_is_read_through_rest(self):
        items, stale = ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.assertEqual(([i['number'] for i in items], stale), ([1, 2], False))
        self.assertEqual(
            [c[3] for c in self.calls], ['repos/o/r/issues?state=open&per_page=1', 'repos/o/r/issues?state=open&per_page=1&page=2']
        )
        self.assertFalse(any('graphql' in ' '.join(c) for c in self.calls))

    def test_an_unchanged_list_is_asked_with_etags_and_kept(self):
        ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.calls.clear()
        items, _ = ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.assertEqual([i['number'] for i in items], [1, 2])
        self.assertTrue(all('If-None-Match' in ' '.join(c) for c in self.calls))

    def test_a_fresh_answer_is_used_with_no_request(self):
        with mock.patch.dict(os.environ, {'GH_LIST_MAX_AGE': '600'}):
            ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
            self.calls.clear()
            ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.assertEqual(self.calls, [])

    def test_below_the_floor_the_last_list_comes_back_stale(self):
        ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.remaining = 10
        ghcache.get_all('o/r', 'repos/o/r/issues?state=closed&per_page=1')  # records the low quota
        self.calls.clear()
        items, stale = ghcache.get_all('o/r', 'repos/o/r/issues?state=open&per_page=1')
        self.assertEqual(([i['number'] for i in items], stale, self.calls), ([1, 2], True, []))
        with self.assertRaises(ghcache.RateLimited):
            ghcache.get_all('o/r', 'repos/o/r/pulls?state=open')
