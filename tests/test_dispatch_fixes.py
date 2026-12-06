"""#560: a failed run becomes one `fix` issue (deduped by signature), a transient failure is resumed once first, and a failure inside
a fix run files nothing. Driven through bin/dispatch with fake gh and orca, on the 4 Dec failures."""
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from tests.test_dispatch_tracer import REPO, StuckPrompt, issue  # noqa: E402
from tests.test_dispatch_frontdesk import FrontDesk, mail  # noqa: E402

CTX = 'ctx_abc123def456'
ENOTFOUND = 'getaddrinfo ENOTFOUND api.anthropic.com\n    at GetAddrInfoReqWrap.onlookup'
NO_DONE = 'Worker ended without worker_done. Last output: running tests'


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
