"""The local merge button and the one ledger it shares with GitHub's merge event.

The owner's five cases (2026-11-12): click then event, event then click, two events together, a mismatched sha, and a runner that was
offline when the merge happened (the sweep finds it later). Each merge is handled once; the other paths only acknowledge.
The click merges on the local review receipt (ship-local-receipt/1) with one pinned REST merge. GitHub (`gh api`) and AO are fakes that
fail on GraphQL or `ao pr merge`, and any socket beyond 127.0.0.1 fails the test."""

import ast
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
import harness
import ledger

# A merge fires the loop's merge event (sf#165); here it runs `true` instead of the real loop.
os.environ.setdefault('MERGE_EVENT_COMMAND', 'true')


def load_button():
    loader = importlib.machinery.SourceFileLoader('merge_button', str(ROOT / 'libexec' / 'merge-button'))
    spec = importlib.util.spec_from_loader('merge_button', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


button = load_button()
A, B, M = 'a' * 40, 'b' * 40, 'm' * 40
# The AO harness's binary in these tests: every call the adapter makes goes through button.run, which each test fakes.
AO = 'fake-ao'


def through_run(adapter, *args, timeout=60, stdin=None):
    return button.run(AO, *args, timeout=timeout)


class WithLedger(unittest.TestCase):
    def notes(self):
        """Every note the button kept, oldest first: what a PR comment used to say (no script posts one, owner 2026-11-17)."""
        return [json.loads(line)['text'] for line in ledger.notes_path().read_text().splitlines()]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(
            os.environ,
            {
                'SHIP_LEDGER_DIR': str(Path(self.tmp.name) / 'ledger'),
                'SDLC_CHECK': 'true',
                'MERGE_EVENT_COMMAND': 'true',
                'SF_HARNESS': 'ao',
            },
        )
        env.start()
        self.addCleanup(env.stop)
        calls = mock.patch.object(harness.Ao, 'call', through_run)
        calls.start()
        self.addCleanup(calls.stop)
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
        self.check_runs, self.annotations = [], {}

    def answer(self, status, body):
        raw = f'HTTP/2.0 {status} X\nX-Ratelimit-Remaining: 4000\nX-Ratelimit-Reset: 9999999999\n\n{json.dumps(body)}'
        return subprocess.CompletedProcess((), 0 if status < 400 else 1, raw, '' if status < 400 else f'gh: HTTP {status}')

    def __call__(self, *command, cwd=None, timeout=900):
        joined = ' '.join(map(str, command))
        self.test.assertNotIn('graphql', joined.lower())
        if command[0] == AO:
            self.test.assertNotEqual(command[1:3], ('pr', 'merge'), 'ao pr merge on the local-first path')
            self.ao.append(command[1:])
            if command[1:3] == ('review', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': []}), '')
            return subprocess.CompletedProcess(command, 0, '', '')
        if command[1:3] == ('pr', 'ready'):
            self.calls.append(('READY', command[3], {}))
            self.pull['draft'] = False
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
        if method == 'GET' and '/check-runs?' in path:
            return self.answer(200, {'check_runs': self.check_runs})
        if method == 'GET' and path.startswith('repos/o/r/check-runs/') and path.endswith('/annotations'):
            return self.answer(200, self.annotations.get(int(path.split('/')[4]), []))
        if method == 'GET' and path.startswith('repos/o/r/commits/') and path.endswith('/status'):
            return self.answer(200, {'state': 'pending', 'statuses': []})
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
        self.assertEqual([c for c in gh.calls if c[1] == 'repos/o/r/pulls/7'], [('GET', 'repos/o/r/pulls/7', {})])  # one PR read
        self.assertFalse([c for c in gh.calls if c[1].endswith('/comments')], 'no script posts a PR comment (owner, 2026-11-17)')
        comment = self.notes()[-1]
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

    def test_a_draft_is_marked_ready_and_merged(self):
        # Owner, 2026-11-15: no PR is ever a draft, so a draft never holds a merge back.
        self.write_receipt()
        gh = FakeGitHub(self, draft=True)
        self.click(gh)
        self.assertEqual([c[0] for c in gh.writes()][:2], ['READY', 'PUT'])
        self.assertEqual(len(gh.merges()), 1)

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
        with mock.patch.object(button, 'run', gh), self.assertRaises(button.NotMerged) as stopped:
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
        source = (ROOT / 'libexec' / 'merge-button').read_text()
        code = source.split('"""', 2)[2]  # past the docstring, which names what it never does
        self.assertNotIn("'graphql'", code.lower())
        self.assertNotIn('/graphql', code.lower())
        self.assertNotIn("'pr', 'merge'", code)
        self.assertNotIn('ghcache.pull_state_or_raise', code)
        self.assertNotIn('claim-pr', code)


BILLING = 'The job was not started because recent account payments have failed or your spending limit needs to be increased.'


def actions_run(run_id, conclusion='failure', annotations=1, name='static / static'):
    return {
        'id': run_id,
        'name': name,
        'status': 'completed',
        'conclusion': conclusion,
        'app': {'slug': 'github-actions'},
        'output': {'title': None, 'summary': None, 'text': None, 'annotations_count': annotations},
    }


class HostedChecks(WithReceipt):
    """Owner, 2026-11-13: hosted checks never hold a merge back unless one really ran and failed; the local receipt is the check."""

    def test_a_check_github_refused_for_billing_does_not_stop_the_merge(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        gh.check_runs = [actions_run(1), actions_run(2, name='reviewed / reviewed')]
        gh.annotations = {1: [{'message': BILLING}], 2: [{'message': BILLING}]}
        done = self.click(gh)
        self.assertEqual(done['merged'], A)
        self.assertEqual(gh.merges(), [('PUT', 'repos/o/r/pulls/7/merge', {'sha': A, 'merge_method': 'squash'})])

    def test_a_check_that_really_ran_and_failed_stops_the_merge(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        failed = actions_run(3, name='tests')
        failed['output'] = {'title': '2 tests failed', 'summary': 'FAILED tests/test_x.py', 'annotations_count': 0}
        gh.check_runs = [failed, actions_run(1)]
        gh.annotations = {1: [{'message': BILLING}]}
        with mock.patch.object(button, 'run', gh), self.assertRaises(button.Refused) as refused:
            button.merge('o/r', 7, A, self.checkout)
        self.assertEqual(str(refused.exception), 'tests ran and failed (failure)')
        self.assertEqual(gh.merges(), [])

    def test_the_confirm_page_says_ci_not_run_and_offers_the_merge(self):
        self.write_receipt()
        gh = FakeGitHub(self)
        gh.check_runs = [actions_run(1)]
        gh.annotations = {1: [{'message': BILLING}]}
        with mock.patch.object(button, 'run', gh):
            body = button.confirm_page('o/r', 7, A, '/c').decode()
        self.assertIn('Hosted CI: CI not run', body)
        self.assertIn('<form method="post"', body)


class Conflict(WithReceipt):
    """A conflict with the base goes to ONE quick agent; its resolution is gated once, pushed pinned and merged by its new sha."""

    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub(self, mergeable=False, mergeable_state='dirty')
        self.spawned, self.git, self.gates = [], [], []
        self.gate_code = 0
        self.spawn_answer = (0, 'Spawned session software-fac-91 in software-factory\n', '')
        self.write_receipt()

    def fake_run(self, *command, cwd=None, timeout=900):
        if command[:2] == (AO, 'spawn'):
            self.spawned.append(command)
            code, out, err = self.spawn_answer
            return subprocess.CompletedProcess(command, code, out, err)
        if command[0] == 'git':
            self.git.append(command)
            if 'push' in command and self.gate_code == 0:
                self.gh.pull['head']['sha'] = command[-1].split(':')[0]  # the branch now points at the pushed resolution
            if 'rev-parse' in command:
                return subprocess.CompletedProcess(command, 0, B + '\n', '')
            if 'merge-tree' in command:
                return subprocess.CompletedProcess(command, 1, 'f' * 40 + '\nbin/ship\nREADME.md\n', '')
            return subprocess.CompletedProcess(command, 0, '', '')
        if command[:2] == (button.SHIP, 'gate'):
            self.gates.append(command)
            return subprocess.CompletedProcess(command, self.gate_code, 'gate output', '')
        return self.gh(*command, cwd=cwd, timeout=timeout)

    def click(self):
        with mock.patch.object(button, 'run', self.fake_run):
            return button.merge('o/r', 7, A, self.checkout)

    def resolved(self, new=B):
        with mock.patch.object(button, 'run', self.fake_run):
            return button.resolved('o/r', 7, A, new, self.checkout)

    def test_a_conflict_calls_the_resolver_once(self):
        done = self.click()
        self.assertEqual(done, {'conflict': A, 'resolving': 'software-fac-91', 'files': ['bin/ship', 'README.md']})
        self.assertEqual(len(self.spawned), 1)
        spawn = self.spawned[0]
        self.assertEqual(spawn[2:6], ('--project', 'r', '--name', f'resolve #7 {A[:9]}'))
        prompt = spawn[spawn.index('--prompt') + 1]
        self.assertIn("keeping BOTH sides' intent", prompt)
        self.assertIn(f'resolved --repo o/r --pr 7 --from {A} --to $(git rev-parse HEAD)', prompt)
        self.assertEqual(self.gh.merges(), [])
        self.assertIn('A quick agent (software-fac-91) resolves it', self.notes()[0])
        again = self.click()
        self.assertEqual(again['handled'], 'already handed to a quick agent')
        self.assertEqual(len(self.spawned), 1)

    def test_the_resolved_head_is_gated_once_pushed_pinned_and_merged_by_its_sha(self):
        self.click()
        done = self.resolved()
        self.assertEqual(done['merged'], B)
        self.assertEqual(done['reviewed'], A)
        self.assertEqual(len(self.gates), 1)
        self.assertEqual(self.gates[0][:2], (button.SHIP, 'gate'))
        push = next(c for c in self.git if 'push' in c)
        self.assertIn(f'--force-with-lease=feature:{A}', push)
        self.assertIn(f'{B}:refs/heads/feature', push)
        self.assertEqual(self.gh.merges(), [('PUT', 'repos/o/r/pulls/7/merge', {'sha': B, 'merge_method': 'squash'})])
        comment = self.notes()[-1]
        self.assertIn(f'The review page showed `{A}`', comment)
        self.assertIn(f'resolved it keeping both sides as `{B}`', comment)
        self.assertIn('`bin/ship`, `README.md`', comment)
        self.assertEqual(ledger.claimed('o/r', 7, B)['reviewed'], A)
        self.assertEqual(ledger.resolution('o/r', 7, A)['state'], 'merged')
        self.assertEqual(self.resolved()['handled'], 'already')
        self.assertEqual(len(self.gh.merges()), 1)

    def test_a_resolution_whose_gate_fails_is_not_pushed_or_merged(self):
        self.click()
        self.gate_code = 1
        with self.assertRaises(button.NotMerged) as said:
            self.resolved()
        self.assertIn(f'the local gate failed on the resolution {B[:9]}', str(said.exception))
        self.assertFalse([c for c in self.git if 'push' in c])
        self.assertEqual(self.gh.merges(), [])

    def test_a_file_the_agent_cannot_resolve_is_named_in_one_line(self):
        self.click()
        with mock.patch.object(button, 'run', self.fake_run):
            line = button.unresolved('o/r', 7, A, 'bin/ship', 'both sides rewrote gate() differently')
            body = button.confirm_page('o/r', 7, A, '/c').decode()
        self.assertEqual(line, 'Not merged: the quick agent could not resolve `bin/ship` (both sides rewrote gate() differently).')
        self.assertIn(line, self.notes()[-1])
        self.assertIn('the quick agent could not resolve bin/ship (both sides rewrote gate() differently)', body)
        self.assertNotIn('<form', body)

    def test_a_resolver_that_cannot_start_says_which_files(self):
        self.spawn_answer = (1, '', 'project not found')
        with self.assertRaises(button.NotMerged) as said:
            self.click()
        self.assertEqual(
            str(said.exception),
            'feature conflicts with main in bin/ship, README.md, and the quick agent could not start: project not found',
        )

    def test_a_resolution_must_build_on_the_reviewed_head(self):
        self.click()

        def not_ancestor(*command, cwd=None, timeout=900):
            if command[0] == 'git' and 'merge-base' in command:
                return subprocess.CompletedProcess(command, 1, '', '')
            return self.fake_run(*command, cwd=cwd, timeout=timeout)

        with mock.patch.object(button, 'run', not_ancestor), self.assertRaises(button.Refused) as refused:
            button.resolved('o/r', 7, A, B, self.checkout)
        self.assertIn('does not contain the reviewed head', str(refused.exception))
        self.assertEqual(self.gates, [])

    def test_the_gate_runs_on_the_commit_that_is_pushed(self):
        self.click()
        with self.assertRaises(button.Refused) as refused:
            self.resolved(new='e' * 40)
        self.assertIn(f'not the resolution {"e" * 9}', str(refused.exception))
        self.assertEqual(self.gates, [])

    def test_nothing_the_button_says_is_stop_ship_or_changes(self):
        # Owner, 2026-11-13: the button never says stop, ship or changes:, and never reverts. Every sentence it can say is checked.
        tree = ast.parse((ROOT / 'libexec' / 'merge-button').read_text())
        docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
        said = [
            n.value
            for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and ' ' in n.value and id(n) not in docstrings
        ]
        self.assertTrue(said)
        for text in said:
            self.assertNotRegex(text.lower(), r'\bstop(ped)?\b|\bship\b|changes:|revert', text)


class OtherHarness(WithReceipt):
    """The same click under a harness that is not AO: the conflict agent and the line to the worker go through the adapter, which records
    them; no AO call is ever made (the AO adapter's calls fail the test)."""

    fake_run = Conflict.fake_run
    click = Conflict.click

    def setUp(self):
        super().setUp()
        self.gh = FakeGitHub(self, mergeable=False, mergeable_state='dirty')
        self.spawned, self.git, self.gates = [], [], []
        self.gate_code = 0
        self.write_receipt()
        refuse = mock.patch.object(harness.Ao, 'call', lambda *a, **k: self.fail(f'an AO call under another harness: {a[1:]}'))
        refuse.start()
        self.addCleanup(refuse.stop)
        self.loop = Path(os.environ['SHIP_LEDGER_DIR']) / 'loop'

    def use(self, name):
        env = mock.patch.dict(os.environ, {'SF_HARNESS': name})
        env.start()
        self.addCleanup(env.stop)

    def lines(self, name):
        return [json.loads(line) for line in (self.loop / name).read_text().splitlines()]

    def test_a_claude_project_coordinator_gets_one_start_request_for_the_conflict(self):
        self.use('claude-project')
        done = self.click()
        request = self.lines('start-requests.jsonl')
        self.assertEqual([(r['key'], r['step'], r['project']) for r in request], [(f'agent:resolve #7 {A[:9]}', 'agent', 'r')])
        self.assertIn(f'resolved --repo o/r --pr 7 --from {A}', request[0]['prompt'])
        self.assertIn('requested in', done['resolving'])
        self.assertEqual(ledger.resolution('o/r', 7, A)['state'], 'resolving')
        self.assertEqual(self.click()['handled'], 'already handed to a quick agent')
        self.assertEqual(len(self.lines('start-requests.jsonl')), 1)

    def test_no_harness_records_the_conflict_and_says_so_on_the_pr(self):
        self.use('none')
        with self.assertRaises(button.NotMerged) as said:
            self.click()
        self.assertIn('the quick agent could not start: no harness starts agents here', str(said.exception))
        held = self.lines('held.jsonl')
        self.assertEqual((held[0]['kind'], held[0]['name']), ('agent', f'resolve #7 {A[:9]}'))
        self.assertEqual(ledger.resolution('o/r', 7, A)['state'], 'no harness')
        self.assertIn('no quick agent started', self.notes()[-1])
        with mock.patch.object(button, 'run', self.fake_run):
            body = button.confirm_page('o/r', 7, A, '/c').decode()
        self.assertIn('no quick agent started', body)

    def test_after_a_merge_the_worker_is_told_through_the_record(self):
        self.use('claude-project')
        self.gh.pull.update(mergeable=True, mergeable_state='clean')
        done = self.click()
        self.assertEqual(done['merged'], A)
        told = done['outcome']['told']
        self.assertEqual((told['ok'], told['how']), (True, 'queued for the coordinator'))
        line = self.lines('messages.jsonl')[0]
        self.assertEqual((line['to']['session'], line['to']['who'], line['by']), ('software-factory-35', 'session', 'merge-button'))
        self.assertIn(f'PR #7 merged at {A[:9]}', line['message'])
        self.assertEqual(done['review'], 'none')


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
            'importlib.machinery.SourceFileLoader("b","libexec/merge-button").load_module()'
        )
        done = subprocess.run(['/usr/bin/python3', '-c', code], cwd=ROOT, text=True, capture_output=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr[-400:])


if __name__ == '__main__':
    unittest.main()
