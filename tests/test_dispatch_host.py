"""The tick runs inside an Orca terminal (acceptance test, 4 Dec 2026): launchd had no Orca caller, so worker-start was refused.
`dispatch loop` binds the Runs and ticks; `dispatch ensure-loop` (what launchd runs) opens that terminal only when the heartbeat is stale."""
import os
import subprocess
import time

from dispatcher import host, launchd
from tests.test_dispatch_tracer import Dispatch


class HostLoop(Dispatch):
    def setUp(self):
        super().setUp()
        self.seed()

    def orca_env(self, **extra):
        saved = {k: os.environ.pop(k) for k in ('ORCA_AGENT_SESSION_ID', 'ORCA_TERMINAL_HANDLE') if k in os.environ}
        self.addCleanup(os.environ.update, saved)
        os.environ.update(extra)
        for k in extra:
            self.addCleanup(os.environ.pop, k, None)


class Host(HostLoop):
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

    def test_a_stale_heartbeat_from_a_gone_loop_opens_a_new_terminal(self):
        gone = subprocess.Popen(['true'])
        gone.wait()
        host.beat_file(self.home).write_text(f'{time.time() - host.STALE - 5} {gone.pid}\n')
        self.run_cli('ensure-loop')
        self.assertEqual(len(self.calls('orca', 'terminal', 'create')), 1)

    def test_a_stale_heartbeat_from_a_loop_still_running_opens_nothing(self):
        # 8 Dec 2026: rounds over 30 minutes on a loaded Mac, and every ensure-loop opened one more loop (three at once)
        host.beat_file(self.home).write_text(f'{time.time() - host.STALE - 5} {os.getpid()}\n')
        self.run_cli('ensure-loop')
        self.assertEqual(self.calls('orca', 'terminal', 'create'), [])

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


class UpdateCode(HostLoop):
    """4 Dec 2026: the loop is one long-lived process, so merged code and dispatcher.yaml edits never took effect."""
    def repo(self):
        import subprocess
        base = self.root / 'code'
        remote, work = base / 'remote.git', base / 'work'
        g = lambda cwd, *a: subprocess.run(['git', '-c', 'user.email=t@t', '-c', 'user.name=t', *a], cwd=cwd, check=True, capture_output=True)
        base.mkdir()
        g(base, 'init', '-q', '--bare', '-b', 'main', str(remote))
        g(base, 'clone', '-q', str(remote), str(work))
        g(work, 'checkout', '-q', '-b', 'main')
        (work / 'a').write_text('1')
        g(work, 'add', '.'); g(work, 'commit', '-qm', 'one'); g(work, 'push', '-q', '-u', 'origin', 'main')
        other = base / 'other'
        g(base, 'clone', '-q', str(remote), str(other))
        return work, other, g

    def test_a_new_commit_on_main_is_pulled_and_reported(self):
        work, other, g = self.repo()
        self.assertFalse(host.update_code(work))
        (other / 'a').write_text('2')
        g(other, 'commit', '-qam', 'two'); g(other, 'push', '-q')
        self.assertTrue(host.update_code(work))
        self.assertEqual((work / 'a').read_text(), '2')

    def test_a_pull_by_someone_else_in_the_checkout_still_restarts_the_loop(self):
        # 5 Dec 2026: the coordinator pulled main in the loop's checkout; the loop's own pull found nothing and ran old code for an hour
        work, other, g = self.repo()
        self.assertFalse(host.update_code(work))
        (other / 'a').write_text('2')
        g(other, 'commit', '-qam', 'two'); g(other, 'push', '-q')
        g(work, 'pull', '-q')
        self.assertTrue(host.update_code(work))

    def test_two_updates_at_once_both_end_at_the_new_head(self):
        # 7 Dec 2026 (#766): two `git pull` in the shared checkout at once failed with 'Cannot fast-forward to multiple branches'
        import contextlib, io, threading
        work, other, g = self.repo()
        for n in range(5):
            (other / 'a').write_text(str(n + 2))
            g(other, 'commit', '-qam', f'c{n}'); g(other, 'push', '-q')
            new = g(other, 'rev-parse', 'HEAD').stdout.decode().strip()
            start, said = threading.Barrier(2), io.StringIO()
            def update():
                start.wait()
                host.update_code(work)
            with contextlib.redirect_stderr(said):
                both = [threading.Thread(target=update) for _ in range(2)]
                [t.start() for t in both]; [t.join() for t in both]
            self.assertEqual(said.getvalue(), '')
            self.assertEqual(g(work, 'rev-parse', 'HEAD').stdout.decode().strip(), new)

    def test_a_dirty_checkout_is_left_alone(self):
        work, other, g = self.repo()
        (other / 'a').write_text('2')
        g(other, 'commit', '-qam', 'two'); g(other, 'push', '-q')
        (work / 'a').write_text('local')
        self.assertFalse(host.update_code(work))
        self.assertEqual((work / 'a').read_text(), 'local')

    def test_bind_runs_ignores_a_worker_that_cannot_coordinate_its_own_run(self):
        import types
        from unittest import mock
        cfg = types.SimpleNamespace(machines={'m': types.SimpleNamespace(run='run_1')})
        bad = types.SimpleNamespace(returncode=1, stderr='error: worker_cannot_coordinate_own_run', stdout='')
        with mock.patch.object(host.subprocess, 'run', return_value=bad):
            self.assertEqual(host.bind_runs(cfg), [])
        other = types.SimpleNamespace(returncode=1, stderr='boom', stdout='')
        with mock.patch.object(host.subprocess, 'run', return_value=other):
            self.assertEqual(len(host.bind_runs(cfg)), 1)

    def test_the_loop_restarts_when_main_moved(self):
        self.orca_env(ORCA_TERMINAL_HANDLE='term_1')
        restarted = []
        orig = host.update_code
        host.update_code = lambda root=None: True
        self.addCleanup(setattr, host, 'update_code', orig)
        orig_bind = host.bind_runs
        host.bind_runs = lambda config: []           # never touch the real orca from a unit test
        self.addCleanup(setattr, host, 'bind_runs', orig_bind)
        class Stop(Exception):
            pass
        def restart():
            restarted.append(1)
            raise Stop()
        from dispatcher import steps
        cfg = steps.load_config(str(self.config))
        with self.assertRaises(Stop):
            host.loop(cfg, self.home, lambda c, s: None, every=0, restart=restart)
        self.assertEqual(restarted, [1])
