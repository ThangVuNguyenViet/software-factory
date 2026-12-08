"""#560: a failed run becomes one `fix` issue (deduped by signature), a transient failure is resumed once first, and a failure inside
a fix run files nothing. Driven through bin/dispatch with fake gh and orca, on the 4 Dec failures."""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_tracer import REPO, StuckPrompt, issue  # noqa: E402
from tests.test_dispatch_frontdesk import FrontDesk, mail  # noqa: E402

CTX = 'ctx_abc123def456'
ENOTFOUND = 'getaddrinfo ENOTFOUND api.anthropic.com\n    at GetAddrInfoReqWrap.onlookup'
NO_DONE = 'Worker ended without worker_done. Last output: running tests'


def git(root, *args) -> str:
    return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, check=True).stdout.strip()


FIX_651 = '8d65d3d3c1a324307dd798827f6da6c13d99a6da'      # PR #651's merge, which closed sf#647 at 07:15:57 UTC on 6 Dec 2026
ERROR_646 = 'ThangVuNguyenViet/software-factory#646: an id, hash or path is outside the last Refs: line'


class Fixes(FrontDesk):
    def fixes(self):
        return [i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i['labels']]]

    def escalate(self, body, ctx=CTX):
        return self.run_stdin(mail('escalation', ctx, body))

    def fix_task(self):
        """A task whose own run is a fix run: the issue carries label fix."""
        self.seed(issue(labels=['fix']))
        self.run_cli('tick')

    def test_worker_ended_without_worker_done_files_one_issue_and_a_repeat_none(self):
        self.started()
        self.assertTrue(self.actions(self.escalate(NO_DONE))[-1].get('asked'))     # sf#656: the first silent stop asks the worker once
        self.assertEqual(self.fixes(), [])
        done = self.escalate(NO_DONE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(self.actions(done)[-1]['handled'])
        self.assertEqual(len(self.fixes()), 1)
        fix = self.fixes()[0]
        self.assertIn('Worker ended without worker_done', fix['body'])
        self.assertIn(f'{REPO}#7', fix['body'])
        self.assertIn('step:grill', [l['name'] for l in fix['labels']])     # in the factory: the normal flow runs on it
        self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1)

    def test_a_worker_that_said_it_is_waiting_on_a_long_run_is_not_a_stop(self):
        # owner, 5 Dec 2026: "Worker stopped without reporting" noise from workers waiting on a test run
        self.started()
        done = self.run_stdin(mail('status', CTX, 'Subject: Waiting: the full suite on brother-vm (bg_run)'))
        self.assertEqual(self.actions(done)[-1], {'action': 'event', 'type': 'status', 'handled': True, 'waiting': True})
        done = self.escalate('Worker stopped without reporting. Last output: started bg1')
        self.assertTrue(self.actions(done)[-1].get('dropped'), done.stdout)
        self.assertEqual(self.fixes(), [])

    def test_a_stop_without_a_waiting_status_is_still_a_failure(self):
        self.started()
        self.escalate('Worker stopped without reporting. Last output: done')
        self.escalate('Worker ended without worker_done. Last output: done')
        self.assertEqual(len(self.fixes()), 1)

    def test_enotfound_is_resumed_once_then_a_repeat_files_one_issue(self):
        self.started()
        first = self.escalate(ENOTFOUND)
        self.assertEqual(self.fixes(), [])
        self.assertEqual(self.actions(first)[0]['action'], 'fix-resume')
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 1)
        self.escalate(ENOTFOUND)
        self.assertEqual(len(self.fixes()), 1)
        self.assertNotIn('step:grill', [l['name'] for l in self.fixes()[0]['labels']])   # outside the factory: a log ticket
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 2)     # audit A3: the repeat goes back to the task's session
        self.escalate(ENOTFOUND)
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'send')), 2)

    def test_a_failure_inside_a_fix_run_files_and_starts_nothing(self):
        self.fix_task()
        before = len(self.starts())
        self.escalate(NO_DONE)          # sf#656: the first silent stop asks the worker once
        done = self.escalate(NO_DONE)
        self.assertEqual(self.actions(done)[0]['action'], 'fix-ignored')
        self.assertEqual(len(self.fixes()), 1)      # only the task itself
        self.assertEqual(len(self.starts()), before)
        self.escalate(ENOTFOUND)
        self.assertEqual(len(self.fixes()), 1)

    def test_an_unknown_escalation_is_still_the_gods_judgement(self):
        self.started()
        done = self.escalate('Blocked: I need the API key for the staging server')
        self.assertFalse(self.actions(done)[-1]['handled'])
        self.assertEqual(self.fixes(), [])

    def test_a_tick_error_repeating_on_the_next_tick_files_one_issue(self):
        self.use_orca = None
        self.seed(issue(step='build', labels=['approved:grill']))
        db = self.db()
        db['orca'] = {'bound': {}, 'workers': {}, 'screens': {}}
        self.state_file.write_text(json.dumps(db))
        (self.bin / 'orca').write_text('#!/bin/sh\necho "worker-start refused: setup exploded" >&2\nexit 1\n')
        self.run_cli('tick')
        self.assertEqual(self.fixes(), [])
        self.run_cli('tick')
        self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1)


    # #654: a fix issue closes when its fix merges, but the dispatcher runs the code it loaded until it restarts. A repeat of the failure
    # in that gap is the fixed failure, not a new one: it files nothing. The ancestry check runs on real git.

    def code_checkout(self):
        """A checkout the dispatcher runs from (DISPATCH_CODE_ROOT) with two commits: before the fix, and the fix."""
        self.code = self.root / 'code'
        self.code.mkdir()
        git(self.code, 'init', '-q')
        for name in ('before', 'the fix'):
            git(self.code, '-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', name)
        self.fix = git(self.code, 'rev-parse', 'HEAD')
        self.before = git(self.code, 'rev-parse', 'HEAD~1')
        env = mock.patch.dict(os.environ, {'DISPATCH_CODE_ROOT': str(self.code)})
        env.start()
        self.addCleanup(env.stop)

    def running(self, sha):
        git(self.code, 'checkout', '-q', sha)

    def close(self, number, merge=None):
        """The fix issue closes: by a PR whose merge is `merge`, or by hand (no PR)."""
        db = self.db()
        found = next(i for i in db['issues'] if i['number'] == number)
        found['closed'] = True
        found['closedByPullRequestsReferences'] = []
        if merge:
            found['closedByPullRequestsReferences'] = [{'number': 651, 'repository': {'name': 'software-factory', 'owner': {'login': 'x'}}}]
            db['prs']['651'] = {'head': merge, 'files': [], 'state': 'MERGED', 'mergeCommit': {'oid': merge}}
        self.state_file.write_text(json.dumps(db))

    def filed_once(self):
        self.started()
        # sf#656: the first silent stop asks the worker once
        self.escalate(NO_DONE)
        self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1)
        return self.fixes()[0]['number']

    def test_a_repeat_whose_fix_merged_but_is_not_running_files_nothing(self):
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number, merge=self.fix)
        done = self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1, 'the fixed failure was filed again')
        self.assertIn({'action': 'fix-not-loaded', 'issue': number}, [{k: a.get(k) for k in ('action', 'issue')} for a in self.actions(done)])

    def test_a_repeat_once_the_fix_is_running_files_a_new_issue(self):
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number, merge=self.fix)
        self.running(self.fix)
        done = self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 2)
        self.assertIn('fix-filed', [a['action'] for a in self.actions(done)])

    def test_a_repeat_the_same_day_after_a_close_by_hand_or_a_fold_files_nothing(self):
        # sf#731 (owner, 7 Dec 2026): one failure files at most one fix issue a day, whether the earlier one was folded or closed
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number)
        self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1)

    def test_an_open_issue_is_known_without_reading_closed_ones(self):
        self.code_checkout()
        self.running(self.before)
        self.filed_once()
        before = len(self.calls('gh', 'issue', 'list'))
        done = self.escalate(NO_DONE)
        self.assertIn('fix-known', [a['action'] for a in self.actions(done)])
        self.assertEqual([c for c in self.calls('gh', 'issue', 'list')[before:] if 'closed' in c], [])     # the repeat reads open issues only

    def test_replay_6_dec_the_646_error_after_647_closed_files_nothing(self):
        """The loop ran 8d65d3d's parent when the #646 error repeated at 07:16:05; sf#654 was filed for it at 07:16:07."""
        if subprocess.run(['git', '-C', str(ROOT), 'cat-file', '-e', f'{FIX_651}^{{commit}}'], capture_output=True).returncode:
            self.skipTest('this clone lacks PR #651')
        self.code_checkout()
        git(self.root, 'clone', '-q', '--shared', '--no-checkout', str(ROOT), 'replay')
        git(self.root / 'replay', 'update-ref', '--no-deref', 'HEAD', f'{FIX_651}^1')
        os.environ['DISPATCH_CODE_ROOT'] = str(self.root / 'replay')
        self.use_orca = None
        self.seed(issue(step='build', labels=['approved:grill']))
        db = self.db()
        db['orca'] = {'bound': {}, 'workers': {}, 'screens': {}}
        self.state_file.write_text(json.dumps(db))
        (self.bin / 'orca').write_text(f'#!/bin/sh\necho "{ERROR_646}" >&2\nexit 1\n')
        for _ in range(3):
            self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1)      # sf#647
        self.close(self.fixes()[0]['number'], merge=FIX_651)
        done = self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1, 'sf#654 was filed again')
        self.assertIn('fix-not-loaded', done.stderr)


MAIL = ROOT / 'tests' / 'fixtures' / 'mail'


class AccountRefusal(unittest.TestCase):
    """sf#881 (ADR 0043): a worker whose model call the AI account refused is not a worker that ended without worker_done. The
    fixtures are the log tails of #880 and #881 verbatim (brother-vm, 8 Dec 2026, 06:18 and 06:24 UTC)."""

    def test_the_880_and_881_stop_reports_are_an_account_refusal_not_a_factory_failure(self):
        from dispatcher import fixes
        for name in ('880-refused-stop.txt', '881-refused-stop.txt'):
            with self.subTest(fixture=name):
                got = fixes.classify((MAIL / name).read_text(), 'grill')
                self.assertEqual((got.kind, got.factory, got.transient), ('account', False, False))

    def test_orcas_not_signed_in_stop_report_is_an_account_refusal(self):
        # 8 Dec 2026, 15:2x: this PR's own critic on the Mac stopped on Pi's 401 "Invalid API key" (Orca: failureKind notSignedIn)
        from dispatcher import fixes
        got = fixes.classify((MAIL / '887-critic-not-signed-in.txt').read_text(), 'review')
        self.assertEqual((got.kind, got.factory), ('account', False))

    def test_each_known_refusal_wording_is_an_account_refusal(self):
        from dispatcher import fixes
        for text in (
                'Error: 401 {"type":"error","error":{"type":"authentication_error","message":"invalid x-api-key"}}',
                'Error: 403 {"type":"error","error":{"type":"permission_error","message":"Your organization has been disabled."}}',
                'multiprovider: provider anthropic has no account available until 06:42:10 (rate limit: every account is cooling down; retry)'):
            with self.subTest(text=text):
                self.assertEqual(fixes.classify('Worker ended without worker_done. Last output:\n' + text, 'build').kind, 'account')

    def test_a_refused_worker_is_not_asked_whether_it_is_waiting(self):
        import tempfile
        from dispatcher import askrelay
        with tempfile.TemporaryDirectory() as state:
            self.assertEqual(askrelay.stop_verdict(Path(state), 'ctx_b6f60caff046', (MAIL / '881-refused-stop.txt').read_text()), 'other')

    def test_a_stop_without_a_refusal_and_a_github_403_are_not_refusals(self):
        from dispatcher import fixes
        self.assertEqual(fixes.classify(NO_DONE, 'grill').kind, 'no-worker-done')
        self.assertEqual(fixes.classify(NO_DONE + '\ngh: HTTP 403: Resource not accessible by integration', 'grill').kind, 'no-worker-done')
        self.assertEqual(fixes.classify('Error: 529 overloaded_error: Overloaded').kind, 'provider')


class StuckFix(StuckPrompt):
    def fixes(self):
        return [i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i['labels']]]

    def test_a_pi_trust_prompt_that_never_becomes_ready_files_one_issue(self):
        self.stuck(self.TRUST)
        for _ in range(3):
            self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1)
        self.assertIn('never became ready', self.fixes()[0]['body'])

    def test_a_stuck_fix_run_files_nothing(self):
        self.stuck(self.TRUST)
        db = self.db()
        db['issues'][0]['labels'].append({'name': 'fix'})
        self.state_file.write_text(json.dumps(db))
        self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1)      # only the task itself


if __name__ == '__main__':
    unittest.main()
