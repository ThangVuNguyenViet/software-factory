"""The local merge button and the one ledger it shares with GitHub's merge event.

The owner's five cases (2026-11-12): click then event, event then click, two events together, a mismatched sha, and a runner that was
offline when the merge happened (the sweep finds it later). Each merge is handled once; the other paths only acknowledge.
GitHub and AO are replaced by fakes; git runs for real where the rebase matters."""

import importlib.machinery
import importlib.util
import json
import os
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


class FakeGitHub:
    """Stands in for the shared GitHub reader: answers with a PR whose state the test sets."""

    def __init__(self, head, state='OPEN', merge_state='CLEAN', ci='SUCCESS', draft=False, base='main'):
        self.pull = {
            'url': 'https://github.com/o/r/pull/7',
            'state': state,
            'isDraft': draft,
            'headRefName': 'feature',
            'headRefOid': head,
            'baseRefName': base,
            'mergeStateStatus': merge_state,
            'mergeable': 'MERGEABLE',
            'mergeCommit': None,
            'ci': ci,
        }

    def __call__(self, *args):
        return dict(self.pull)


class Button(WithLedger):
    def setUp(self):
        super().setUp()
        self.checkout = tempfile.mkdtemp(dir=self.tmp.name)
        self.ao_calls = []

    def fake_ao(self, merged_by_ao):
        def run(*command, cwd=None, timeout=900):
            if command[:1] == (button.AO,):
                self.ao_calls.append(command[1:])
                if command[1:3] == ('pr', 'merge'):
                    merged_by_ao()
                    return subprocess.CompletedProcess(command, 0, '{}', '')
                if command[1:3] == ('review', 'ls'):
                    return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': []}), '')
            return subprocess.CompletedProcess(command, 0, '', '')

        return run

    def test_a_link_records_the_page_and_is_loopback_only(self):
        url = button.link('o/r', 7, A, port=8765)
        parts = urllib.parse.urlparse(url)
        self.assertEqual((parts.scheme, parts.hostname, parts.port, parts.path), ('http', '127.0.0.1', 8765, '/merge'))
        self.assertEqual(urllib.parse.parse_qs(parts.query)['sha'], [A])
        self.assertEqual(ledger.reviewed('o/r', 7), A)

    def test_a_sha_the_page_did_not_show_is_refused_before_anything_runs(self):
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A)
        with mock.patch.object(button, 'pull_state', gh), self.assertRaises(button.Refused) as refused:
            button.merge('o/r', 7, B, self.checkout)
        self.assertIn('latest review page shows aaaaaaaaa', str(refused.exception))
        events = Path(self.checkout, 'plans/reports/loop/events.jsonl').read_text()
        self.assertIn('"merge-click"', events)  # logged before refusing

    def test_a_branch_that_moved_after_the_page_is_refused(self):
        ledger.record_reviewed('o/r', 7, A)
        with mock.patch.object(button, 'pull_state', FakeGitHub(head=B)), self.assertRaises(button.Refused) as refused:
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn('moved to bbbbbbbbb', str(refused.exception))

    def test_a_draft_is_refused(self):
        ledger.record_reviewed('o/r', 7, A)
        with mock.patch.object(button, 'pull_state', FakeGitHub(head=A, draft=True)), self.assertRaises(button.Refused):
            button.merge('o/r', 7, A, self.checkout)

    def test_a_clean_head_on_current_main_merges_through_ao_and_is_handled_once(self):
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A)

        def merged():
            gh.pull.update(state='MERGED', mergeCommit={'oid': M})

        with (
            mock.patch.object(button, 'pull_state', gh),
            mock.patch.object(button, 'run', self.fake_ao(merged)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
        ):
            done = button.merge('o/r', 7, A, self.checkout)
        self.assertEqual(done['merged'], A)
        self.assertIn(('pr', 'merge', '7', '--url', 'https://github.com/o/r/pull/7', '--expected-head-sha', A), self.ao_calls)
        self.assertEqual(done['outcome']['verdict'], 'seen')
        self.assertEqual(done['review'], 'none')
        self.assertEqual(done['outcome']['review_warning'], 'Merged without a finished code review (state: none).')
        later = after_merge.settle('o/r', 7, {'headRefOid': A, 'mergeCommit': {'oid': M}, 'headRefName': 'feature'}, A, Path('/c'))
        self.assertTrue(later['already'])
        self.assertEqual(self.handled, [('seen', 7)])

    def unknown_to_ao(self, merged, claim_ok=True, retry_ok=True, sessions=()):
        """An AO that answers PR_NOT_FOUND to the first merge, as it did for #93 once software-factory-51 was archived."""
        merges = []

        def run(*command, cwd=None, timeout=900):
            args = command[1:]
            self.ao_calls.append(args)
            if args[:2] == ('pr', 'merge'):
                merges.append(args)
                if len(merges) == 1:
                    return subprocess.CompletedProcess(command, 1, '', 'error: PR_NOT_FOUND: Unknown PR')
                if not retry_ok:
                    return subprocess.CompletedProcess(command, 1, '', 'error: PR_PRECONDITIONS')
                merged()
                return subprocess.CompletedProcess(command, 0, '{}', '')
            if args[:2] == ('session', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'data': list(sessions)}), '')
            if args[:2] == ('session', 'claim-pr'):
                return subprocess.CompletedProcess(command, 0 if claim_ok else 1, '', '' if claim_ok else 'session not found')
            if args[:2] == ('review', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': []}), '')
            return subprocess.CompletedProcess(command, 0, '', '')

        return run

    def pinned_merges(self):
        return [c for c in self.ao_calls if c[:2] == ('pr', 'merge')]

    def test_a_pr_ao_lost_is_claimed_for_the_live_owner_and_merged_at_the_same_pin(self):
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A)
        owners = [
            {'id': 'sf-51', 'status': 'exited', 'branch': 'feature'},
            {'id': 'sf-60', 'status': 'working', 'branch': 'feature'},
        ]
        with (
            mock.patch.object(button, 'pull_state', gh),
            mock.patch.object(
                button, 'run', self.unknown_to_ao(lambda: gh.pull.update(state='MERGED', mergeCommit={'oid': M}), sessions=owners)
            ),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
        ):
            done = button.merge('o/r', 7, A, self.checkout)
        self.assertEqual(done['merged'], A)
        self.assertIn(('session', 'claim-pr', 'sf-60', 'https://github.com/o/r/pull/7'), self.ao_calls)
        pinned = ('pr', 'merge', '7', '--url', 'https://github.com/o/r/pull/7', '--expected-head-sha', A)
        self.assertEqual(self.pinned_merges(), [pinned, pinned])

    def test_with_no_live_owner_the_pr_is_claimed_for_the_fallback_session(self):
        self.assertEqual(button.FALLBACK_SESSION, 'software-factory-35')
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A)
        with (
            mock.patch.object(button, 'pull_state', gh),
            mock.patch.object(button, 'run', self.unknown_to_ao(lambda: gh.pull.update(state='MERGED', mergeCommit={'oid': M}))),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
        ):
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn(('session', 'claim-pr', 'software-factory-35', 'https://github.com/o/r/pull/7'), self.ao_calls)

    def test_a_retry_that_still_fails_says_why_and_never_merges_unpinned(self):
        ledger.record_reviewed('o/r', 7, A)
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch.object(button, 'run', self.unknown_to_ao(lambda: None, retry_ok=False)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
            self.assertRaises(button.Stopped) as stopped,
        ):
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn('claimed for software-factory-35', str(stopped.exception))
        self.assertIn('PR_PRECONDITIONS', str(stopped.exception))
        self.assertEqual(len(self.pinned_merges()), 2)
        self.assertTrue(all(c[-2:] == ('--expected-head-sha', A) for c in self.pinned_merges()))

    def test_a_failed_claim_stops_before_a_second_merge(self):
        ledger.record_reviewed('o/r', 7, A)
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch.object(button, 'run', self.unknown_to_ao(lambda: None, claim_ok=False)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
            self.assertRaises(button.Stopped) as stopped,
        ):
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn('claiming it for software-factory-35 failed: session not found', str(stopped.exception))
        self.assertEqual(len(self.pinned_merges()), 1)

    def ao_without_github(self, rest):
        """AO that cannot reach GitHub (SCM_UNAVAILABLE); `rest` answers the owner's `gh api -X PUT .../merge`."""

        def run(*command, cwd=None, timeout=900):
            if command[0] == button.ghcache.GH:
                self.gh_calls.append(command[1:])
                return rest()
            self.ao_calls.append(command[1:])
            if command[1:3] == ('pr', 'merge'):
                return subprocess.CompletedProcess(command, 1, '', 'error: SCM_UNAVAILABLE: SCM unavailable')
            if command[1:3] == ('review', 'ls'):
                return subprocess.CompletedProcess(command, 0, json.dumps({'reviews': []}), '')
            return subprocess.CompletedProcess(command, 0, '', '')

        self.gh_calls = []
        return run

    def test_when_ao_cannot_reach_github_the_click_merges_through_rest_at_the_same_pin(self):
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A)

        def rest():
            gh.pull.update(state='MERGED', mergeCommit={'oid': M})
            return subprocess.CompletedProcess((), 0, json.dumps({'merged': True, 'sha': M}), '')

        with (
            mock.patch.object(button, 'pull_state', gh),
            mock.patch.object(button, 'run', self.ao_without_github(rest)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
        ):
            done = button.merge('o/r', 7, A, self.checkout, rest_fallback=True)
        self.assertEqual(done['via'], 'github rest')
        self.assertEqual(self.gh_calls, [('api', '-X', 'PUT', 'repos/o/r/pulls/7/merge', '-f', f'sha={A}', '-f', 'merge_method=squash')])

    def test_without_a_click_ao_being_unable_to_reach_github_stops_in_plain_words(self):
        ledger.record_reviewed('o/r', 7, A)
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch.object(button, 'run', self.ao_without_github(lambda: self.fail('no REST merge from a script'))),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
            self.assertRaises(button.Stopped) as stopped,
        ):
            button.merge('o/r', 7, A, self.checkout)
        self.assertIn('AO could not read the PR from GitHub', str(stopped.exception))
        self.assertIn('(SCM_UNAVAILABLE)', str(stopped.exception))
        self.assertEqual(self.gh_calls, [])

    def test_a_rest_merge_github_refuses_says_so_and_merges_nothing(self):
        ledger.record_reviewed('o/r', 7, A)
        refused = lambda: subprocess.CompletedProcess((), 1, json.dumps({'message': 'Head branch was modified.'}), 'HTTP 409')
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch.object(button, 'run', self.ao_without_github(refused)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
            self.assertRaises(button.Stopped) as stopped,
        ):
            button.merge('o/r', 7, A, self.checkout, rest_fallback=True)
        self.assertIn('the branch moved: Head branch was modified.', str(stopped.exception))
        self.assertIn('Nothing merged', str(stopped.exception))

    def test_ao_codes_read_in_plain_words(self):
        said = button.plain('error: PR_NOT_MERGEABLE: Pull request is not mergeable')
        self.assertEqual(
            said,
            'GitHub says the PR cannot be merged as it is: closed, a draft, or conflicting (its branch may be being rebased) (PR_NOT_MERGEABLE)',
        )
        self.assertIn('(SCM_UNAVAILABLE)', button.plain('SCM_UNAVAILABLE'))
        self.assertEqual(button.plain('something else'), 'something else')

    def test_ci_failing_on_the_head_stops_without_merging(self):
        ledger.record_reviewed('o/r', 7, A)
        gh = FakeGitHub(head=A, merge_state='UNSTABLE', ci='FAILURE')
        with (
            mock.patch.object(button, 'pull_state', gh),
            mock.patch.object(button, 'run', self.fake_ao(lambda: None)),
            mock.patch.object(button, 'rebase_onto_base', return_value=(A, None)),
            self.assertRaises(button.Stopped),
        ):
            button.merge('o/r', 7, A, self.checkout)
        self.assertFalse(any(call[:2] == ('pr', 'merge') for call in self.ao_calls))

    def test_waiting_for_clean_gives_up_after_the_timeout(self):
        gh = FakeGitHub(head=A, merge_state='BLOCKED', ci='PENDING')
        ticks = iter(range(0, 10_000, 30))
        with mock.patch.object(button, 'pull_state', gh), self.assertRaises(button.Stopped) as stopped:
            button.wait_until_clean('o/r', 7, A, timeout=60, every=30, clock=lambda: next(ticks), sleep=lambda s: None)
        self.assertIn('BLOCKED with CI PENDING', str(stopped.exception))


class Rebase(unittest.TestCase):
    """rebase_onto_base against a real local origin: on current main nothing moves; behind main it rebases, gates, and pushes with a
    lease on the page's sha; a conflict refuses and pushes nothing."""

    def git(self, cwd, *args):
        return subprocess.run(
            ['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', str(cwd), *args], text=True, capture_output=True, check=True
        ).stdout.strip()

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(subprocess.run, ['rm', '-rf', str(self.tmp)], check=False)
        self.origin, self.checkout = self.tmp / 'origin.git', self.tmp / 'checkout'
        subprocess.run(['git', 'init', '-q', '--bare', '-b', 'main', str(self.origin)], check=True)
        subprocess.run(['git', 'clone', '-q', str(self.origin), str(self.checkout)], check=True, capture_output=True)
        (self.checkout / 'a.txt').write_text('base\n')
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'base')
        self.git(self.checkout, 'push', '-q', 'origin', 'HEAD:main')
        self.git(self.checkout, 'switch', '-qc', 'feature')
        (self.checkout / 'b.txt').write_text('feature\n')
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', 'feature')
        self.git(self.checkout, 'push', '-q', 'origin', 'feature')
        self.sha = self.git(self.checkout, 'rev-parse', 'HEAD')
        self.git(self.checkout, 'switch', '-q', 'main')
        self.gate = self.tmp / 'ship'
        self.gate.write_text('#!/bin/sh\necho gate ran >> "$GATE_LOG"\n')
        self.gate.chmod(0o755)
        self.log = self.tmp / 'gate.log'
        self.pull = {'baseRefName': 'main', 'headRefName': 'feature'}

    def rebase(self):
        env = mock.patch.dict(
            os.environ,
            {
                'GATE_LOG': str(self.log),
                'GIT_AUTHOR_NAME': 't',
                'GIT_AUTHOR_EMAIL': 't@t',
                'GIT_COMMITTER_NAME': 't',
                'GIT_COMMITTER_EMAIL': 't@t',
            },
        )
        with env, mock.patch.object(button, 'SHIP', str(self.gate)):
            return button.rebase_onto_base(str(self.checkout), self.pull, self.sha)

    def advance_main(self, name, text):
        self.git(self.checkout, 'switch', '-q', 'main')
        (self.checkout / name).write_text(text)
        self.git(self.checkout, 'add', '.')
        self.git(self.checkout, 'commit', '-qm', f'main changes {name}')
        self.git(self.checkout, 'push', '-q', 'origin', 'main')

    def test_on_current_main_nothing_is_rebased_or_gated(self):
        self.assertEqual(self.rebase(), (self.sha, None))
        self.assertFalse(self.log.exists())

    def test_behind_main_it_rebases_gates_and_pushes_with_a_lease(self):
        self.advance_main('c.txt', 'main\n')
        head, rebased = self.rebase()
        self.assertNotEqual(head, self.sha)
        self.assertEqual(rebased, {'from': self.sha, 'to': head, 'base': 'main'})
        self.assertEqual(self.log.read_text(), 'gate ran\n')
        self.assertEqual(self.git(self.origin, 'rev-parse', 'feature'), head)
        self.assertEqual(self.git(self.origin, 'merge-base', 'main', 'feature'), self.git(self.origin, 'rev-parse', 'main'))
        self.assertEqual(len(self.git(self.checkout, 'worktree', 'list').splitlines()), 1)

    def test_a_conflict_with_main_refuses_and_pushes_nothing(self):
        self.advance_main('b.txt', 'main wrote this\n')
        with self.assertRaises(button.Refused) as refused:
            self.rebase()
        self.assertIn('conflicts with current main', str(refused.exception))
        self.assertEqual(self.git(self.origin, 'rev-parse', 'feature'), self.sha)

    def test_a_push_someone_made_after_the_page_breaks_the_lease(self):
        self.advance_main('c.txt', 'main\n')
        other = self.tmp / 'other'
        subprocess.run(['git', 'clone', '-q', '-b', 'feature', str(self.origin), str(other)], check=True, capture_output=True)
        (other / 'd.txt').write_text('unseen\n')
        self.git(other, 'add', '.')
        self.git(other, 'commit', '-qm', 'pushed after the page')
        self.git(other, 'push', '-q', 'origin', 'feature')
        with self.assertRaises(button.Refused) as refused:
            self.rebase()
        self.assertIn('push was refused', str(refused.exception))


class Server(WithLedger):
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

    def test_get_shows_a_confirm_form_and_changes_nothing(self):
        ledger.record_reviewed('o/r', 7, A)
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch.object(button, 'review_state', return_value='running'),
            mock.patch.object(button, 'merge') as merge,
        ):
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertIn('<form method="post" action="/merge">', body)
        self.assertIn('Code review for this commit: running', body)
        merge.assert_not_called()

    def test_a_waived_review_shows_without_a_warning(self):
        ledger.record_reviewed('o/r', 7, A)
        with (
            mock.patch.object(button, 'pull_state', FakeGitHub(head=A)),
            mock.patch('after_merge.recorded_review', return_value='waived'),
            mock.patch.object(button, 'review_state') as live,
        ):
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertIn('<p class="">Code review for this commit: waived</p>', body)
        live.assert_not_called()

    def test_post_acts_once_per_token(self):
        ledger.record_reviewed('o/r', 7, A)
        with mock.patch.object(button, 'pull_state', FakeGitHub(head=A)), mock.patch.object(button, 'review_state', return_value='none'):
            self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        token = next(iter(button.TOKENS))
        with mock.patch.object(button, 'merge', return_value={'merged': A}) as merge:
            self.assertIn('Merged', self.post(token))
            self.assertEqual(self.post(token), 403)
            self.assertEqual(self.post('made-up'), 403)
        merge.assert_called_once_with('o/r', '7', A, '/c', rest_fallback=True)

    def test_a_page_for_another_sha_gets_no_form(self):
        ledger.record_reviewed('o/r', 7, B)
        with mock.patch.object(button, 'pull_state', FakeGitHub(head=A)), mock.patch.object(button, 'review_state', return_value='none'):
            body = self.get({'repo': 'o/r', 'pr': '7', 'sha': A, 'checkout': '/c'})
        self.assertNotIn('<form', body)
        self.assertIn('latest review page shows bbbbbbbbb', body)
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
