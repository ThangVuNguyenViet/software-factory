"""sf#837 (ADR 0041, Q3; #843, #844): Orca saying a worker's run is not found, or the workspace it ran in was removed, on a resume or a
send, is a gone worker: the task gets a fresh session briefed from the issue, logged once, and no fix issue. Orca's two answers are the
real ones from carehub#1270 (#843) and carehub#1230 (#844)."""
import json
import time
import unittest

from dispatcher import gate, weekly
from tests.test_dispatch_tick_now import Case
from tests.test_dispatch_tracer import REPO, issue, worker_block

OLD = 'ctx_abc123def456'
RUN_843 = ('error: run_not_found: Run run_b8dc5ffe829e was not found or is inspect-only. Orchestration mutation request ID: '
           '780f6152-1ec9-4f56-9fb7-6533e41b20ef.')
SEND_844 = ("error: runtime_error: The workspace Dispatch ctx_c37008c442a2's worker ran in was removed; start a new worker with "
            'worker-start. No effects were applied.')


class GoneWorker(Case):
    def resume_with(self, command, *messages):
        """A build task whose implementor is resumed this tick (told grill, now build); Orca answers `command` with `messages`."""
        self.seed(issue(step='build', labels=['approved:grill'], extra=[worker_block((OLD, 'build', 'grill'))]))
        db = self.db()
        db['orca'] = {'bound': {}, 'screens': {}, 'workers': {OLD: {
            'dispatchId': OLD, 'runId': 'run_0123456789ab', 'liveness': 'live', 'stage': 'input_accepted', 'terminal': 't1'}}}
        self.state_file.write_text(json.dumps(db))
        self.orca_fails(command, *messages)
        return self.run_cli('tick')

    def check_replaced(self, done):
        self.assertEqual(done.returncode, 0, done.stderr)
        gone = [a for a in self.actions(done) if a['action'] == 'worker-gone']
        self.assertEqual(len(gone), 1, done.stdout + done.stderr)
        self.assertEqual(gone[0]['replaces'], OLD)
        self.assertEqual(len(self.calls('orca', 'orchestration', 'worker-start')), 1)
        self.assertEqual(self.filed(), [])
        block = next(c['body'] for c in self.db()['issues'][0]['comments'] if 'dispatch:workers' in c['body'])
        self.assertNotIn(OLD, block)                    # the fresh session took the gone one's place
        self.assertIn(gone[0]['dispatch'], block)
        again = self.run_cli('tick')                   # the next tick resumes the fresh session and files nothing
        self.assertEqual(self.filed(), [])
        self.assertNotIn('worker-gone', [a['action'] for a in self.actions(again)])

    def test_843_run_not_found_on_the_bind_gets_a_fresh_session_and_no_fix_issue(self):
        self.check_replaced(self.resume_with('run-use', RUN_843))

    def test_844_workspace_removed_on_the_send_gets_a_fresh_session_and_no_fix_issue(self):
        self.check_replaced(self.resume_with('send', SEND_844))

    def test_another_orca_error_on_the_send_is_a_tick_error_held_for_its_own_pr(self):
        # it names a factory task in build with a PR and no file: held, not filed (Q1), and never a gone worker
        refused = 'error: agent_server_route_refused: use --on'
        first = self.resume_with('send', refused, refused)
        second = self.run_cli('tick')
        said = [a['action'] for a in self.actions(first) + self.actions(second)]
        self.assertNotIn('worker-gone', said)
        self.assertIn('"action": "fix-held"', first.stderr + second.stderr)
        self.assertEqual(self.filed(), [])


class WeeklyCount(unittest.TestCase):
    def test_the_weekly_page_counts_gone_workers_replaced(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            now = time.time()
            for n in range(3):
                gate.log(Path(tmp), 'worker-gone', task=f'{REPO}#{n}', replaces=f'ctx_{n}')
            self.assertEqual(weekly.gone_workers(Path(tmp), now - 3600, now + 1), 3)
            self.assertEqual(weekly.gone_workers(Path(tmp), now + 10, now + 20), 0)


if __name__ == '__main__':
    unittest.main()
