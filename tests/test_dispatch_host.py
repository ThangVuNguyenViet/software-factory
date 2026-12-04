"""The tick runs inside an Orca terminal (acceptance test, 4 Dec 2026): launchd had no Orca caller, so worker-start was refused.
`dispatch loop` binds the Runs and ticks; `dispatch ensure-loop` (what launchd runs) opens that terminal only when the heartbeat is stale."""
import json
import os
import time

from dispatcher import host, launchd
from tests.test_dispatch_tracer import Dispatch


class Host(Dispatch):
    def setUp(self):
        super().setUp()
        self.seed()

    def orca_env(self, **extra):
        saved = {k: os.environ.pop(k) for k in ('ORCA_AGENT_SESSION_ID', 'ORCA_TERMINAL_HANDLE') if k in os.environ}
        self.addCleanup(os.environ.update, saved)
        os.environ.update(extra)
        for k in extra:
            self.addCleanup(os.environ.pop, k, None)

    def test_ensure_loop_opens_one_orca_terminal_running_the_loop(self):
        done = self.run_cli('ensure-loop')
        self.assertEqual(done.returncode, 0, done.stderr)
        made = self.calls('orca', 'terminal', 'create')
        self.assertEqual(len(made), 1)
        cmd = made[0][made[0].index('--command') + 1]
        self.assertIn('bin/dispatch', cmd)
        self.assertIn(' loop', cmd)
        self.assertEqual(made[0][made[0].index('--worktree') + 1], host.WORKSPACE)
        self.run_cli('ensure-loop')                     # the new loop has its window: no second terminal
        self.assertEqual(len(self.calls('orca', 'terminal', 'create')), 1)

    def test_a_fresh_heartbeat_opens_nothing(self):
        host.beat_file(self.home).write_text(f'{time.time()} 1\n')
        self.run_cli('ensure-loop')
        self.assertEqual(self.calls('orca', 'terminal', 'create'), [])

    def test_a_stale_heartbeat_opens_a_new_terminal(self):
        host.beat_file(self.home).write_text(f'{time.time() - host.STALE - 5} 1\n')
        self.run_cli('ensure-loop')
        self.assertEqual(len(self.calls('orca', 'terminal', 'create')), 1)

    def test_the_loop_refuses_to_run_outside_orca(self):
        self.orca_env()
        done = self.run_cli('loop', '--rounds', '1', '--every', '0')
        self.assertEqual(done.returncode, 2)
        self.assertIn('not inside an Orca terminal', done.stderr)

    def test_one_round_binds_the_run_then_ticks_and_beats(self):
        self.orca_env(ORCA_TERMINAL_HANDLE='term_1')
        self.seed()
        done = self.run_cli('loop', '--rounds', '1', '--every', '0')
        self.assertEqual(done.returncode, 0, done.stderr)
        names = [c[2] for c in self.calls('orca') if c[1] == 'orchestration']
        self.assertEqual(names[0], 'run-use')
        self.assertTrue(host.fresh(self.home))

    def test_launchd_runs_ensure_loop_and_the_dry_run_agent_still_ticks(self):
        self.assertEqual(launchd.build()['ProgramArguments'][-1], 'ensure-loop')
        self.assertEqual(launchd.build(dry_run=True)['ProgramArguments'][-2:], ['tick', '--dry-run'])
