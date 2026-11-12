"""The local merge button and the one ledger it shares with GitHub's merge event.

The owner's five cases (2026-11-12): click then event, event then click, two events together, a mismatched sha, and a runner that was
offline when the merge happened (the sweep finds it later). Each merge is handled once; the other paths only acknowledge.
The click merges on the local review receipt (ship-local-receipt/1) with one pinned REST merge. GitHub (`gh api`) and AO are fakes that
fail on GraphQL or `ao pr merge`, and any socket beyond 127.0.0.1 fails the test."""

import hashlib
import hmac
import importlib.machinery
import importlib.util
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import ClassVar
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import after_merge
import ledger


def load_button():
    loader = importlib.machinery.SourceFileLoader('merge_button', str(ROOT / 'bin' / 'merge-button'))
    spec = importlib.util.spec_from_loader('merge_button', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


button = load_button()
A, B, M = 'a' * 40, 'b' * 40, 'm' * 40


class WithLedger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {'SHIP_LEDGER_DIR': str(Path(self.tmp.name) / 'ledger')})
        env.start()
        self.addCleanup(env.stop)
        self.handled = []
        reaction = mock.patch.object(
            after_merge, 'settle_seen', side_effect=lambda repo, pr, pull: self.handled.append(('seen', pr)) or {'closed': [9]}
        )
        reaction.start()
        self.addCleanup(reaction.stop)


class Ledger(WithLedger):
    def test_the_first_claim_wins_and_the_rest_acknowledge(self):
        self.assertTrue(ledger.claim('o/r', 7, A, 'merge-button'))
        self.assertFalse(ledger.claim('o/r', 7, A, 'github'))
        self.assertFalse(ledger.claim('o/r', 7, A, 'sweep'))
        self.assertEqual(ledger.claimed('o/r', 7, A)['source'], 'merge-button')
        self.assertEqual([a['source'] for a in ledger.acknowledgements('o/r', 7, A)], ['github', 'sweep'])

    def test_two_claims_at_the_same_moment_have_one_winner(self):
        wins, start = [], threading.Barrier(8)

        def race(n):
            start.wait()
            wins.append(ledger.claim('o/r', 7, A, f'path{n}'))

        threads = [threading.Thread(target=race, args=(n,)) for n in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(wins), [False] * 7 + [True])

    def test_the_page_record_keeps_earlier_pages(self):
        ledger.record_reviewed('o/r', 7, A, page='p1')
        ledger.record_reviewed('o/r', 7, B, page='p2')
        self.assertEqual(ledger.reviewed('o/r', 7), B)
        self.assertEqual(json.loads((ledger.root() / 'reviewed' / 'o__r#7.json').read_text())['history'][0]['sha'], A)

    def test_a_second_click_while_one_merges_is_refused(self):
        other = (
            'import sys;sys.path.insert(0,sys.argv[1]);import ledger\n'
            'try:\n  ledger.merging("o/r",7).__enter__();print("took it")\nexcept ledger.Busy:\n  print("busy")'
        )
        with ledger.merging('o/r', 7):
            second = subprocess.run([sys.executable, '-c', other, str(ROOT / 'loop/scripts')], text=True, capture_output=True, check=False)
            self.assertEqual(second.stdout.strip(), 'busy', second.stderr)
        with ledger.merging('o/r', 7):
            pass  # released after the first


class ExactlyOnce(WithLedger):
    """The owner's five cases, through the real claim and reaction code."""

    PULL: ClassVar[dict] = {
        'headRefName': 'x',
        'headRefOid': A,
        'mergeCommit': {'oid': M},
        'baseRefName': 'main',
        'closingIssuesReferences': [],
    }

    def event(self, reviewed=A, pull=None):
        return after_merge.settle('o/r', 7, pull or self.PULL, reviewed, Path('/c'))

    def click(self):
        if not ledger.claim('o/r', 7, A, 'merge-button'):
            return 'acknowledged'
        outcome = after_merge.settle_claimed('o/r', 7, A, A, M, review='ineligible', pull=self.PULL)
        ledger.finish('o/r', 7, A, outcome)
        return outcome

    def test_click_then_event(self):
        self.assertEqual(self.click()['verdict'], 'seen')
        later = self.event()
        self.assertTrue(later['already'])
        self.assertEqual(later['by'], 'merge-button')
        self.assertEqual(self.handled, [('seen', 7)])

    def test_event_then_click(self):
        self.assertEqual(self.event()['verdict'], 'seen')
        self.assertEqual(self.click(), 'acknowledged')
        self.assertEqual(self.handled, [('seen', 7)])

    def test_two_events_together(self):
        outcomes = []
        threads = [threading.Thread(target=lambda: outcomes.append(self.event())) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sorted(bool(o.get('already')) for o in outcomes), [False, True])
        self.assertEqual(self.handled, [('seen', 7)])

    def test_a_mismatched_sha_gets_one_note_naming_both_shas(self):
        moved = {**self.PULL, 'headRefOid': B}
        first = self.event(reviewed=A, pull=moved)
        self.assertEqual(first['note'], f'The review page showed `{A}`; the merged head is `{B}`.')
        again = self.event(reviewed=A, pull=moved)
        self.assertTrue(again['already'])
        self.assertEqual(len(ledger.acknowledgements('o/r', 7, B)), 1)
        self.assertEqual(self.handled, [])

    def test_a_merge_the_runner_missed_is_handled_by_the_sweep(self):
        # Runner offline: no event ran. The sweep later sees the merged PR and calls the same settle with source 'sweep'.
        swept = after_merge.settle('o/r', 7, self.PULL, A, Path('/c'), source='sweep')
        self.assertEqual(swept['verdict'], 'seen')
        self.assertEqual(ledger.claimed('o/r', 7, A)['source'], 'sweep')
        self.assertTrue(self.event()['already'])  # the runner comes back and delivers the old event
        self.assertEqual(self.handled, [('seen', 7)])

    def test_missing_evidence_never_reverts(self):
        """Owner ruling (2026-11-12, every project): no page, no reviewed sha, an unfinished review and a different sha are notes only."""
        git_calls = []
        real_run = after_merge.run

        def watch(*command, cwd=None):
            git_calls.append(command)
            return subprocess.CompletedProcess(command, 1, '', 'not in this test')

        cases = {
            'no page': lambda: after_merge.settle('o/r', 1, {**self.PULL}, None, Path('/c')),
            'no reviewed sha': lambda: after_merge.settle_claimed('o/r', 2, A, None, M, pull=self.PULL),
            'unfinished review': lambda: after_merge.settle_claimed(
                'o/r', 3, B, A, M, review='ineligible', pull={**self.PULL, 'headRefOid': B}
            ),
            'different sha': lambda: after_merge.settle('o/r', 4, {**self.PULL, 'headRefOid': B}, A, Path('/c')),
        }
        with mock.patch.object(after_merge, 'run', watch):
            for name, case in cases.items():
                outcome = case()
                self.assertIn('note', outcome, name)
                self.assertNotIn('revert', json.dumps(outcome).lower(), name)
        self.assertEqual([c for c in git_calls if 'revert' in c or ('pr', 'create') == c[1:3]], [])
        self.assertFalse(hasattr(after_merge, 'propose_revert'))
        self.assertIs(after_merge.run, real_run)

    def test_merged_without_a_finished_review_is_said_loudly(self):
        outcome = self.click()
        self.assertEqual(outcome['review_warning'], 'Merged without a finished code review (state: ineligible).')
        self.assertIn(
            '**Merged without a finished code review (state: ineligible).**', '\n'.join(after_merge.merge_lines({'settled': outcome}))
        )
        self.assertIsNone(after_merge.review_line('up_to_date'))

    def test_a_head_the_button_rebased_counts_as_the_reviewed_commit(self):
        rebased = after_merge.settle_claimed(
            'o/r', 7, B, A, M, rebased={'from': A, 'to': B, 'base': 'main'}, pull={**self.PULL, 'headRefOid': B}
        )
        self.assertEqual(rebased['verdict'], 'seen')
        self.assertEqual(self.handled, [('seen', 7)])


def no_network(host_port, *args, **kwargs):
    host = host_port[0] if isinstance(host_port, tuple) else host_port
    if host not in ('127.0.0.1', 'localhost'):
        raise AssertionError(f'network call to {host} in a test')
    return REAL_CONNECT(host_port, *args, **kwargs)


REAL_CONNECT = socket.create_connection


class FakeGitHub:
    """The owner's `gh api -i` for one PR, by REST only. A GraphQL call or `ao pr merge` fails the test. The PUT merge is the only
    call that changes the PR; it honours the sha pin as GitHub does."""

    def __init__(self, test, head=A, state='open', draft=False, mergeable=True, mergeable_state='blocked', body='Closes #9.'):
        self.test, self.calls, self.ao = test, [], []
        self.pull = {
            'html_url': 'https://github.com/o/r/pull/7',
            'state': state,
            'merged': False,
            'draft': draft,
            'head': {'ref': 'feature', 'sha': head},
            'base': {'ref': 'main'},
            'mergeable': mergeable,
            'mergeable_state': mergeable_state,  # blocked: CI never reports (Actions is billing-blocked)
            'merge_commit_sha': None,
            'body': body,
        }
        self.issues = {9: {'number': 9, 'state': 'open'}}
        self.refuse_merge = None

    def answer(self, status, body):
        raw = f'HTTP/2.0 {status} X\nX-Ratelimit-Remaining: 4000\nX-Ratelimit-Reset: 9999999999\n\n{json.dumps(body)}'
        return subprocess.CompletedProcess((), 0 if status < 400 else 1, raw, '' if status < 400 else f'gh: HTTP {status}')

    def __call__(self, *command, cwd=None, timeout=900):
        joined = ' '.join(map(str, command))
        self.test.assertNotIn('graphql', joined.lower())
        if command[0] == button.AO:
            self.test.assertNotEqual(command[1:3], ('pr', 'merge'), 'ao pr merge on the local-first path')
            self.ao.append(command[1:])
            if command[1:3] == ('review', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': []}), '')
            return subprocess.CompletedProcess(command, 0, '', '')
        self.test.assertEqual(command[:4], (button.ghcache.GH, 'api', '-i', '-X'))
        method, path, fields = command[4], command[5], dict(f.split('=', 1) for f in command[7::2])
        self.calls.append((method, path, fields))
        if (method, path) == ('GET', 'repos/o/r/pulls/7'):
            return self.answer(200, self.pull)
        if (method, path) == ('PUT', 'repos/o/r/pulls/7/merge'):
            if self.pull['merged'] or self.refuse_merge:
                return self.answer(self.refuse_merge or 405, {'message': 'Pull Request is not mergeable'})
            if fields.get('sha') != self.pull['head']['sha']:
                return self.answer(409, {'message': 'Head branch was modified. Review and try the merge again.'})
            self.pull.update(merged=True, state='closed', merge_commit_sha=M)
            return self.answer(200, {'merged': True, 'sha': M})
        if (method, path) == ('POST', 'repos/o/r/issues/7/comments'):
            return self.answer(201, {'id': 1})
        if path.startswith('repos/o/r/issues/'):
            issue = self.issues.get(int(path.rsplit('/', 1)[1]))
            if issue is None:
                return self.answer(404, {'message': 'Not Found'})
            if method == 'PATCH':
                issue.update(state=fields['state'])
            return self.answer(200, issue)
        self.test.fail(f'unexpected GitHub call {method} {path}')

    def merges(self):
        return [c for c in self.calls if c[0] == 'PUT']

    def writes(self):
        return [c for c in self.calls if c[0] != 'GET']


class WithReceipt(WithLedger):
    def setUp(self):
        super().setUp()
        key = Path(self.tmp.name) / 'ship-page.key'
        key.write_text('k' * 64 + '\n')
        env = mock.patch.dict(os.environ, {'SHIP_PAGE_KEY': str(key)})
        env.start()
        self.addCleanup(env.stop)
        net = mock.patch.object(socket, 'create_connection', no_network)
        net.start()
        self.addCleanup(net.stop)
        self.checkout = tempfile.mkdtemp(dir=self.tmp.name)
        self.page = Path(self.tmp.name) / 'review.html'
        self.page.write_text('<h1>PR 7</h1>')

    def write_receipt(self, head=A, gate='passed', gate_commit=None, sign=True, **changes):
        receipt = {
            'schema': 'ship-local-receipt/1',
            'repo': 'o/r',
            'pr': 7,
            'head': head,
            'base': 'c' * 40,
            'page': str(self.page),
            'pageSha256': hashlib.sha256(self.page.read_bytes()).hexdigest(),
            'merge': f'http://127.0.0.1:8765/merge?repo=o%2Fr&pr=7&sha={head}',
            'gate': {
                'state': gate,
                'position': None,
                'commit': gate_commit or head,
                'steps': [{'step': 'tests', 'exitCode': 0, 'seconds': 3}],
            },
            'session': 'software-factory-35',
            'reported': '2026-11-12T09:30:00Z',
            'at': '2026-11-12T09:30:00Z',
            **changes,
        }
        receipt['sig'] = ledger.receipt_sig(ledger.page_key(), receipt) if sign else 'f' * 64
        path = ledger.receipt_path('o/r', 7, head)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt))
        return receipt

    def click(self, gh, sha=A):
        with mock.patch.object(button, 'run', gh):
            return button.merge('o/r', 7, sha, self.checkout)


class Receipt(WithReceipt):
    def test_a_valid_receipt_reads_back(self):
        self.write_receipt()
        found, why = ledger.receipt('o/r', 7, A)
        self.assertIsNone(why)
        self.assertEqual(found['head'], A)

    def test_the_signature_is_hmac_over_sorted_compact_json_without_sig(self):
        receipt = {'b': 1, 'a': {'d': 2, 'c': 'é'}, 'sig': 'x'}
        canonical = b'{"a":{"c":"\\u00e9","d":2},"b":1}'
        self.assertEqual(ledger.receipt_sig('key', receipt), hmac.new(b'key', canonical, hashlib.sha256).hexdigest())

    def test_each_broken_field_is_named(self):
        cases = {
            'sig': {'sign': False},
            'gate.state': {'gate': 'queued'},
            'gate.commit': {'gate_commit': B},
            'schema': {'schema': 'other/1'},
            'repo': {'repo': 'o/other'},
            'pr': {'pr': 8},
        }
        for field, change in cases.items():
            self.write_receipt(**change)
            found, why = ledger.receipt('o/r', 7, A)
            self.assertIsNone(found, field)
            self.assertIn(f'({field})', why, field)

    def test_a_page_edited_after_the_receipt_is_refused(self):
        self.write_receipt()
        self.page.write_text('<h1>edited</h1>')
        self.assertIn('(pageSha256)', ledger.receipt('o/r', 7, A)[1])

    def test_no_key_no_merge(self):
        self.write_receipt()
        os.environ['SHIP_PAGE_KEY'] = str(Path(self.tmp.name) / 'missing.key')
        self.assertIn('no page key', ledger.receipt('o/r', 7, A)[1])


class Button(WithReceipt):
    def test_a_link_records_the_page_and_is_loopback_only(self):
        url = button.link('o/r', 7, A, port=8765)
        parts = urllib.parse.urlparse(url)
        self.assertEqual((parts.scheme, parts.hostname, parts.port, parts.path), ('http', '127.0.0.1', 8765, '/merge'))
        self.assertEqual(urllib.parse.parse_qs(parts.query)['sha'], [A])
        self.assertEqual(ledger.reviewed('o/r', 7), A)

    def test_a_click_with_a_receipt_merges_once_pinned_without_waiting_for_ci(self):
        self.write_receipt()
        gh = FakeGitHub(self)  # mergeable_state blocked: CI never reports
        done = self.click(gh)
        self.assertEqual(done['merged'], A)
        self.assertEqual(done['mergeCommit'], M)
        self.assertEqual(gh.merges(), [('PUT', 'repos/o/r/pulls/7/merge', {'sha': A, 'merge_method': 'squash'})])
        self.assertEqual([c for c in gh.calls if c[1] == 'repos/o/r/pulls/7'], [('GET', 'repos/o/r/pulls/7', {})])  # one read
        comment = next(c for c in gh.calls if c[0] == 'POST')[2]['body']
        self.assertIn(f'Merged `{A}`', comment)
        self.assertIn(f'Gate: passed on `{A}` (tests ok)', comment)
        self.assertIn(str(self.page), comment)
        self.assertEqual(done['outcome']['closed'], [9])
        self.assertEqual(gh.issues[9]['state'], 'closed')
        self.assertEqual(ledger.claimed('o/r', 7, A)['source'], 'merge-button')
        self.assertTrue(any(c[:3] == ('send', '--session', 'software-factory-35') for c in gh.ao))
        self.assertFalse([c for c in gh.calls if c[0] == 'DELETE'])
        events = Path(self.checkout, 'plans/reports/loop/events.jsonl').read_text()
        self.assertIn('"merge-click"', events)

    def test_a_second_click_handles_nothing_twice(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        self.click(gh)
        writes = list(gh.writes())
        again = self.click(gh)
        self.assertEqual(again['handled'], 'already')
        self.assertEqual(gh.writes(), writes)
        self.assertEqual(len(gh.merges()), 1)

    def test_the_merge_event_after_a_click_only_acknowledges(self):
        self.write_receipt()
        self.click(FakeGitHub(self))
        later = after_merge.settle('o/r', 7, {'headRefOid': A, 'mergeCommit': {'oid': M}, 'headRefName': 'feature'}, A, Path('/c'))
        self.assertTrue(later['already'])
        self.assertEqual(self.handled, [])  # the event closed nothing: the click's bookkeeping already did

    def refused(self, gh, sha=A):
        with self.assertRaises(button.Refused) as refused:
            self.click(gh, sha)
        self.assertEqual(gh.writes(), [])
        return str(refused.exception)

    def test_no_receipt_is_refused(self):
        self.assertIn('no local review receipt for aaaaaaaaa', self.refused(FakeGitHub(self)))

    def test_a_head_other_than_the_receipt_is_refused(self):
        self.write_receipt(head=A)
        why = self.refused(FakeGitHub(self, head=B), sha=B)
        self.assertIn('no local review receipt for bbbbbbbbb', why)
        why = self.refused(FakeGitHub(self, head=B), sha=A)
        self.assertIn('the branch moved to bbbbbbbbb', why)

    def test_a_draft_is_refused(self):
        self.write_receipt()
        self.assertIn('the PR is a draft', self.refused(FakeGitHub(self, draft=True)))

    def test_a_conflict_is_refused(self):
        self.write_receipt()
        self.assertIn('feature conflicts with main', self.refused(FakeGitHub(self, mergeable=False, mergeable_state='dirty')))

    def test_a_gate_that_has_not_passed_is_refused(self):
        self.write_receipt(gate='failed')
        self.assertIn('the gate has not passed: it is failed (gate.state)', self.refused(FakeGitHub(self)))

    def test_a_short_sha_is_refused_before_github_is_asked(self):
        gh = FakeGitHub(self)
        self.assertIn('full 40-character commit', self.refused(gh, sha='a' * 12))
        self.assertEqual(gh.calls, [])

    def test_a_sha_the_latest_page_does_not_show_is_refused(self):
        self.write_receipt()
        ledger.record_reviewed('o/r', 7, B)
        self.assertIn('latest review page shows bbbbbbbbb', self.refused(FakeGitHub(self)))

    def test_a_merge_github_refuses_says_so_and_claims_nothing(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        gh.refuse_merge = 405
        with mock.patch.object(button, 'run', gh), self.assertRaises(button.Stopped) as stopped:
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn('GitHub says it cannot be merged as it is: Pull Request is not mergeable. Nothing merged.', str(stopped.exception))
        self.assertIsNone(ledger.claimed('o/r', 7, A))
        self.assertEqual([c[0] for c in gh.writes()], ['PUT'])

    def test_below_the_quota_floor_github_is_not_asked(self):
        self.write_receipt()
        button.ghcache._note_rate('o/r', {'x-ratelimit-remaining': '10', 'x-ratelimit-reset': '9999999999'})
        gh = FakeGitHub(self)
        self.assertIn('quota is below', self.refused(gh))
        self.assertEqual(gh.calls, [])

    def test_linked_issues_come_from_the_body(self):
        body = 'Closes #9, fixes o/r#12 and Resolves: #9. See #4. Fixes other/x#5.'
        self.assertEqual(button.linked_issues('o/r', body), [9, 12])

    def test_a_pr_with_no_live_worker_merges_with_no_claim(self):
        # Braise, 12 Nov: no live braise worker; claiming for software-factory-35 gave PR_PROJECT_MISMATCH. The button claims nothing.
        self.write_receipt(session=None)
        gh = FakeGitHub(self)
        done = self.click(gh)
        self.assertEqual(done['merged'], A)
        self.assertEqual(len(gh.merges()), 1)
        self.assertEqual([c for c in gh.ao if c[:1] == ('session',) or 'claim-pr' in c], [])
        self.assertEqual([c for c in gh.ao if c[:1] != ('review',)], [])  # with no session to tell, AO is only read for its review
        self.assertNotIn('told', done['outcome'])

    def test_no_graphql_and_no_ao_merge_in_the_source(self):
        source = (ROOT / 'bin' / 'merge-button').read_text()
        code = source.split('"""', 2)[2]  # past the docstring, which names what it never does
        self.assertNotIn("'graphql'", code.lower())
        self.assertNotIn('/graphql', code.lower())
        self.assertNotIn("'pr', 'merge'", code)
        self.assertNotIn('ghcache.pull_state_or_raise', code)
        self.assertNotIn('claim-pr', code)


class Server(WithReceipt):
    """The confirm page acts only on POST with a fresh one-time token, and listens on 127.0.0.1 only."""

    def setUp(self):
        super().setUp()
        self.server = button.ThreadingHTTPServer(('127.0.0.1', 0), button.Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.shutdown)
        button.TOKENS.clear()

    def get(self, query):
        return urllib.request.urlopen(f'http://127.0.0.1:{self.port}/merge?{urllib.parse.urlencode(query)}').read().decode()

    def post(self, token):
        data = urllib.parse.urlencode({'token': token}).encode()
        try:
            return urllib.request.urlopen(urllib.request.Request(f'http://127.0.0.1:{self.port}/merge', data=data)).read().decode()
        except urllib.error.HTTPError as failed:
            return failed.code

    def test_it_binds_to_loopback_only(self):
        self.assertEqual(self.server.server_address[0], '127.0.0.1')

    def test_get_shows_the_receipt_and_a_confirm_form_and_changes_nothing(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        with mock.patch.object(button, 'run', gh), mock.patch.object(button, 'merge') as merge:
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertIn('<form method="post" action="/merge">', body)
        self.assertIn(f'head <code>{A}</code>', body)
        self.assertIn(f'Gate: passed on <code>{A[:12]}</code>', body)
        self.assertIn(f'href="{self.page.as_uri()}"', body)
        self.assertIn('Code review for this commit: none', body)
        self.assertNotIn('CI', body)
        self.assertEqual(gh.writes(), [])
        merge.assert_not_called()

    def test_a_waived_review_shows_without_a_warning(self):
        self.write_receipt()
        with (
            mock.patch.object(button, 'run', FakeGitHub(self)),
            mock.patch('after_merge.recorded_review', return_value='waived'),
            mock.patch.object(button, 'review_state') as live,
        ):
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertIn('<p class="">Code review for this commit: waived</p>', body)
        live.assert_not_called()

    def test_post_acts_once_per_token(self):
        self.write_receipt()
        with mock.patch.object(button, 'run', FakeGitHub(self)):
            self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        token = next(iter(button.TOKENS))
        with mock.patch.object(button, 'merge', return_value={'merged': A}) as merge:
            self.assertIn('Merged', self.post(token))
            self.assertEqual(self.post(token), 403)
            self.assertEqual(self.post('made-up'), 403)
        merge.assert_called_once_with('o/r', '7', A, '/c')

    def test_a_click_through_the_server_merges_once(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        with mock.patch.object(button, 'run', gh):
            self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': self.checkout})
            token = next(iter(button.TOKENS))
            self.assertIn('Merged', self.post(token))
            self.assertEqual(self.post(token), 403)
        self.assertEqual(len(gh.merges()), 1)

    def test_no_receipt_gets_no_form_and_says_why(self):
        with mock.patch.object(button, 'run', FakeGitHub(self)):
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertNotIn('<form', body)
        self.assertIn('no local review receipt for aaaaaaaaa', body)
        self.assertEqual(button.TOKENS, {})


@unittest.skipUnless(Path('/usr/bin/python3').exists(), 'no /usr/bin/python3')
class RunsOnTheMacsPython(unittest.TestCase):
    def test_the_button_and_the_ledger_import_on_python_3_9(self):
        code = (
            'import importlib.machinery,sys;sys.path.insert(0,"loop/scripts");import ledger;'
            'importlib.machinery.SourceFileLoader("b","bin/merge-button").load_module()'
        )
        done = subprocess.run(['/usr/bin/python3', '-c', code], cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])


if __name__ == '__main__':
    unittest.main()
