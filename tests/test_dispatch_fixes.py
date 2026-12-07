"""#560: a failed run becomes one `fix` issue (deduped by signature), a transient failure is resumed once first, and a failure inside
a fix run files nothing. Driven through bin/dispatch with fake gh and orca, on the 4 Dec failures."""
import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_tracer import REPO, Dispatch, StuckPrompt, issue  # noqa: E402
from tests.test_dispatch_frontdesk import FrontDesk, mail  # noqa: E402
from tests import test_dispatch_resume as resume  # noqa: E402  (a module, so its tests are not collected here twice)
from dispatcher import fixes, host  # noqa: E402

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

    def close(self, number, merge=None, hours_ago=0.0):
        """The fix issue closes `hours_ago` hours ago: by a PR whose merge is `merge`, or by hand (no PR)."""
        db = self.db()
        found = next(i for i in db['issues'] if i['number'] == number)
        found['closed'] = True
        found['closedAt'] = datetime.fromtimestamp(time.time() - hours_ago * 3600, timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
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

    # ADR 0041 (owner, 7 Dec 2026): a repeat of a signature closed in the last 24 hours is a comment on that issue, which reopens; the
    # 6 Dec brother-vm failures filed #720 to #731 because each issue was closed within two minutes.

    def comments_of(self, number):
        return [c['body'] for c in next(i for i in self.db()['issues'] if i['number'] == number)['comments']]

    def test_a_repeat_once_the_fix_is_running_reopens_its_issue_with_the_log_tail(self):
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number, merge=self.fix)
        self.running(self.fix)
        done = self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1)
        self.assertIn('fix-reopened', [a['action'] for a in self.actions(done)])
        self.assertFalse(self.fixes()[0].get('closed'))
        self.assertIn('Worker ended without worker_done', self.comments_of(number)[-1])

    def test_a_repeat_within_24_hours_of_a_close_by_hand_comments_and_reopens(self):
        # sf#731 filed nothing new the same day; ADR 0041 keeps that and adds the comment and the reopen
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number, hours_ago=23)
        self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 1)
        self.assertFalse(self.fixes()[0].get('closed'))
        self.assertIn('Worker ended without worker_done', self.comments_of(number)[-1])

    def test_a_repeat_a_day_after_the_close_files_a_new_issue(self):
        self.code_checkout()
        self.running(self.before)
        number = self.filed_once()
        self.close(number, hours_ago=25)
        self.escalate(NO_DONE)
        self.assertEqual(len(self.fixes()), 2)
        self.assertEqual(self.comments_of(number), [])

    def test_a_repeat_of_an_open_signature_comments_its_log_tail_once(self):
        number = self.filed_once()
        self.escalate('Worker ended without worker_done. Last output: tests/test_merge.py failed')
        self.escalate('Worker ended without worker_done. Last output: tests/test_merge.py failed')
        self.assertEqual(len(self.fixes()), 1)
        self.assertEqual(len(self.comments_of(number)), 1)          # the same tail again adds nothing
        self.assertIn('tests/test_merge.py failed', self.comments_of(number)[0])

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


class Signature(unittest.TestCase):
    """ADR 0041: a failure is signed by the step that raised it and the error's kind, never its text."""

    # sf#633: one failed approved merge named different files and commits each time (sf#622, #633, #639, #643)
    MERGE_A = ('/Users/x/Workspace/software-factory/bin/ship merge 1185 --commit b47ab00d3bfed135e446f3d1affc9de6c512974c --repo '
               'Braise-Lab/carehub: Not merged: main conflicts with ThangVuNguyenViet/carehub-1181-build in services/carehub-inbox/drizzle/'
               'meta/0071_snapshot.json, services/carehub-inbox/src/schema.ts.')
    MERGE_B = ('/Users/x/Workspace/software-factory/bin/ship merge 1190 --commit 0f3a9e1c27d4b5a6e8f9c0d1e2f3a4b5c6d7e8f9 --repo '
               'Braise-Lab/carehub: Not merged: main conflicts with ThangVuNguyenViet/carehub-1190-build in apps/web/src/routes/inbox.tsx.')

    def test_two_failures_of_one_step_differing_in_numbers_shas_and_files_have_one_signature(self):
        a = fixes.tick_error(self.MERGE_A, step='merge', exc_class='MergeError')
        b = fixes.tick_error(self.MERGE_B, step='merge', exc_class='MergeError')
        self.assertEqual(a.signature, b.signature)
        self.assertEqual(a.signature, 'tick-error:merge:MergeError')
        self.assertNotEqual(a.signature, fixes.tick_error(self.MERGE_A, step='verify', exc_class='MergeError').signature)

    def test_an_orca_error_is_signed_by_its_code_not_its_command_line(self):
        a = fixes.tick_error('orca orchestration worker-show --dispatch ctx_de7bc6786709 --json --environment brother-vm: error: '
                             'remote_runtime_unavailable: Could not connect to the remote Orca runtime.', step='grill', exc_class='OrcaError')
        b = fixes.tick_error('orca orchestration send --to dispatch:ctx_0123456789ab --environment brother-vm: error: '
                             'remote_runtime_unavailable: Could not connect to the remote Orca runtime.', step='grill', exc_class='OrcaError')
        self.assertEqual(a.signature, 'tick-error:grill:remote_runtime_unavailable')
        self.assertEqual(a.signature, b.signature)

    def test_start_refused_is_keyed_by_step_and_error_kind(self):
        a = fixes.classify('orca orchestration worker-start --repo /Users/x/Workspace/carehub --name build-1181: worker-start refused: '
                           'error: workspace_setup_failed: setup script /Users/x/Workspace/carehub/.orca/setup.sh exited 1', 'build', 'build')
        b = fixes.classify('orca orchestration worker-start --repo /Users/x/Workspace/recsys --name build-22: worker-start refused: '
                           'error: workspace_setup_failed: setup script /Users/x/Workspace/recsys/bin/setup exited 127', 'build', 'build')
        self.assertEqual(a.kind, 'start-refused')
        self.assertEqual(a.signature, 'start-refused:build:workspace_setup_failed')
        self.assertEqual(a.signature, b.signature)

    def test_an_unreachable_machine_is_an_outage_never_a_factory_fix(self):
        self.assertTrue(fixes.unreachable('error: remote_runtime_unavailable: Could not connect to the remote Orca runtime.'))
        self.assertTrue(fixes.unreachable('ssh: connect to host brother-vm port 22: Connection refused'))
        self.assertTrue(fixes.unreachable('ssh: connect to host brother-vm port 22: Operation timed out'))
        self.assertFalse(fixes.unreachable('Not merged: main conflicts with the branch'))
        failure = fixes.outage('brother-vm', 31 * 60)
        self.assertEqual((failure.kind, failure.signature, failure.factory), ('outage', 'outage:brother-vm', False))


# The eight fix issues one brother-vm outage filed on 6 Dec 2026 (gh issue list: their createdAt, UTC)
OUTAGE_6_DEC = ['19:53:49', '19:57:03', '20:00:00', '20:00:06', '20:02:44', '20:02:52', '20:06:26', '20:06:33']
ERROR_720 = ('orca orchestration worker-show --dispatch ctx_de7bc6786709 --json --environment brother-vm: error: remote_runtime_unavailable: '
             'Could not connect to the remote Orca runtime.')


def at(hms: str) -> float:
    return datetime.strptime(f'2026-12-06T{hms}Z', '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=timezone.utc).timestamp()


class Outage(Dispatch):
    block, orca_worker, grill_task = resume.ResumeLost.block, resume.ResumeLost.orca_worker, resume.ResumeLost.grill_task   # not its tests

    def test_replay_6_dec_the_eight_failures_file_nothing_inside_30_minutes_and_one_outage_after(self):
        state = self.root / 'outage-state'
        self.assertEqual([host.outage_due(state, 'brother-vm', ERROR_720, now=at(t)) for t in OUTAGE_6_DEC], [None] * 8)
        self.assertIsNone(host.outage_due(state, 'brother-vm', ERROR_720, now=at('20:23:00')))     # 29 minutes after the first
        down = host.outage_due(state, 'brother-vm', ERROR_720, now=at('20:24:00'))
        self.assertIsNotNone(down, 'not due 31 minutes after the first failure')
        self.assertGreater(down, host.OUTAGE_AFTER)
        host.outage_filed(state, 'brother-vm')
        self.assertIsNone(host.outage_due(state, 'brother-vm', ERROR_720, now=at('20:30:00')))     # filed once
        host.outage_over(state, 'brother-vm')
        self.assertIsNone(host.outage_due(state, 'brother-vm', ERROR_720, now=at('21:00:00')))     # a new outage starts its own clock

    def fixes(self):
        return [i for i in self.db()['issues'] if 'fix' in [l['name'] for l in i['labels']]]

    def test_ticks_while_the_vm_does_not_answer_file_one_outage_after_30_minutes(self):
        self.grill_task(machine='brother-vm')
        db = self.db()
        db['orca']['fail'] = {'worker-show': ['error: remote_runtime_unavailable: Could not connect to the remote Orca runtime.'] * 20}
        self.state_file.write_text(json.dumps(db))
        for _ in OUTAGE_6_DEC:
            done = self.run_cli('tick')
            self.assertEqual(self.fixes(), [], done.stdout)
        clock = self.home / 'outages.json'      # the outage began 31 minutes ago
        self.assertTrue(clock.exists(), 'the tick kept no outage clock')
        seen = json.loads(clock.read_text())
        seen['brother-vm']['since'] = time.time() - 31 * 60
        clock.write_text(json.dumps(seen))
        done = self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1, done.stdout + done.stderr)
        filed = self.fixes()[0]
        self.assertIn('outage', [l['name'] for l in filed['labels']])
        self.assertNotIn('step:grill', [l['name'] for l in filed['labels']])     # an outage is not a factory fix
        self.assertIn('brother-vm', filed['title'])
        self.run_cli('tick')
        self.assertEqual(len(self.fixes()), 1)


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
