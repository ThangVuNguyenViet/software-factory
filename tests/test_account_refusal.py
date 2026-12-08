"""sf#881 (ADR 0043, docs/account-refusal-stop-design.md): a worker stopped by the AI account is waited out, never filed.

8 Dec 2026, 06:18 and 06:24 UTC: Anthropic refused brother-vm's account (403 oauth_not_allowed_for_organization); Orca mailed a stop
report for each worker; the dispatcher asked the first whether it was waiting and filed the second as a factory fix with a design session
(#880, #881). Driven through `bin/dispatch event` and `bin/dispatch tick` with the fake gh and Orca of test_dispatch_tracer, on the real
stop report of #881 (tests/fixtures/mail/881-refused-stop.txt), from the stop report to the owner's waiting list."""

import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'tests'))
import test_dispatch_frontdesk as frontdesk_tests  # noqa: E402  (modules: their test classes are not run again here)
import test_machine_outage as outage_tests  # noqa: E402
from test_dispatch_frontdesk import mail  # noqa: E402
from test_dispatch_tracer import issue  # noqa: E402
from dispatcher import ledger  # noqa: E402

STOP_881 = (ROOT / 'tests' / 'fixtures' / 'mail' / '881-refused-stop.txt').read_text()
RESUME = 'Resume: the AI account refused your last call'


class RefusedWorld(outage_tests.World):
    """Workers on brother-vm and the record of the refused ones (helpers only)."""
    run_stdin = frontdesk_tests.FrontDesk.run_stdin

    def refused(self, ctx):
        """The #881 stop report, verbatim, from the worker `ctx`."""
        return self.run_stdin(STOP_881.replace('ctx_b6f60caff046', ctx))

    def sends_to(self, ctx):
        return [c for c in self.calls('orca', 'orchestration', 'send') if f'dispatch:{ctx}' in c]

    def resumes(self, ctx):
        return [c for c in self.sends_to(ctx) if c[c.index('--subject') + 1] == RESUME]

    def activity(self, ctx, what):
        db = self.db()
        db['orca']['workers'][ctx]['activity'] = what
        self.state_file.write_text(json.dumps(db))

    def refused_ago(self, minutes, last_resume_minutes, machine='brother-vm'):
        """The refusal began `minutes` ago and each worker's last resume was `last_resume_minutes` ago (the record a tick reads)."""
        path = self.home / 'refused' / f'{machine}.json'
        self.assertTrue(path.exists(), f'no refused worker on record for {machine}')
        record = json.loads(path.read_text())
        record['since'] = time.time() - minutes * 60
        for w in record['workers'].values():
            w['at'] = time.time() - last_resume_minutes * 60
        path.write_text(json.dumps(record))

    def refusal_lines(self):
        try:
            items = json.loads((self.home / 'waiting.json').read_text())['items']
        except (OSError, ValueError):
            return []
        return [i for i in items if i['key'].startswith('refused:')]

class Refused(RefusedWorld):
    def test_a_refusal_stop_asks_nothing_and_files_nothing_and_neither_does_a_repeat(self):
        self.world('brother-vm')
        for _ in range(2):
            done = self.refused('ctx_aaaaaaaa0007')
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertTrue(self.actions(done)[-1]['handled'], done.stdout)
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])
        self.assertEqual(self.sends_to('ctx_aaaaaaaa0007'), [])

    def test_the_owner_sees_the_machine_after_30_minutes_and_the_line_goes_when_its_workers_work_again(self):
        self.world('brother-vm', 'brother-vm')
        ctxs = ('ctx_aaaaaaaa0007', 'ctx_aaaaaaaa0008')
        for ctx in ctxs:
            self.refused(ctx)
            self.activity(ctx, 'idle')
        self.run_cli('tick')
        self.assertEqual([self.resumes(c) for c in ctxs], [[], []])            # not before 15 minutes
        self.refused_ago(16, 16)
        self.run_cli('tick')
        self.assertEqual([len(self.resumes(c)) for c in ctxs], [1, 1])
        self.assertEqual(self.refusal_lines(), [])                              # the owner hears after 30 minutes, not before
        self.refused_ago(31, 16)
        done = self.run_cli('tick')
        self.assertEqual([len(self.resumes(c)) for c in ctxs], [2, 2])
        lines = self.refusal_lines()
        self.assertEqual(len(lines), 1, done.stderr[-2000:])
        self.assertIn('brother-vm', lines[0]['title'])
        self.assertIn('2 tasks wait', lines[0]['what'])
        self.run_stdin(mail('worker_done', ctxs[0]))                            # one worker works again: it says so
        self.activity(ctxs[1], 'working')                                       # the other's resumed turn is seen running
        self.refused_ago(46, 16)
        self.run_cli('tick')
        self.assertEqual([len(self.resumes(c)) for c in ctxs], [2, 2])
        self.assertEqual(self.refusal_lines(), [])
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])

    def test_a_worker_that_said_it_was_waiting_and_then_was_refused_is_still_resumed(self):
        # critic on #887: the Waiting note made the refusal stop 'quiet' before it was read, so the worker was never resumed
        self.world('brother-vm')
        self.run_stdin(mail('status', 'ctx_aaaaaaaa0007', 'Subject: Waiting: the full suite (bg_run)'))
        self.refused('ctx_aaaaaaaa0007')
        self.activity('ctx_aaaaaaaa0007', 'idle')
        self.refused_ago(16, 16)
        self.run_cli('tick')
        self.assertEqual(len(self.resumes('ctx_aaaaaaaa0007')), 1)
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])

    def test_a_refusal_in_a_fix_run_is_waited_out_too(self):
        ref = {'dispatch': 'ctx_aaaaaaaa0007', 'run': 'run_0123456789ab', 'machine': 'brother-vm', 'role': 'build', 'step': 'build',
               'sent': ['build']}
        block = {'body': ledger.WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [ref], 'artifacts': {}}) + '\n```',
                 'url': 'https://x/issues/7#issuecomment-71'}
        self.seed(issue(number=7, step='build', labels=['fix', 'approved:grill'], extra=[block]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {'ctx_aaaaaaaa0007': {
            'dispatchId': 'ctx_aaaaaaaa0007', 'runId': 'run_0123456789ab', 'liveness': 'live', 'state': 'ready', 'stage': 'settled',
            'activity': 'idle', 'terminal': 'term_x'}}}
        self.state_file.write_text(json.dumps(db))
        self.refused('ctx_aaaaaaaa0007')
        self.refused_ago(16, 16)
        self.run_cli('tick')
        self.assertEqual(len(self.resumes('ctx_aaaaaaaa0007')), 1)
        self.assertEqual(self.calls('gh', 'issue', 'create'), [])


if __name__ == '__main__':
    unittest.main()
