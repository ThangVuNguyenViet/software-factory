"""Ship runs outlive the session that started them (bin/shiprun.py, sf#231).

18 Nov 2026: the owner restarted the Claude app and every ship run an agent session had started died with it. A run now goes on in a
session of its own; the caller waits for it and gets its output and exit code, and `ship wait <id>` follows it from anywhere. Each test
ends its caller the ways a closing app or harness does: SIGHUP and SIGTERM to the caller's process group, and SIGKILL.
"""

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'tests' / 'fixtures' / 'ship_detach' / 'step.py'
SHIP = ROOT / 'bin' / 'ship'
GATE_RUN = ROOT / 'libexec' / 'gate-run'
CENSUS = ROOT / 'libexec' / 'gate-census'


class DetachCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.runs = root / 'runs'
        self.marker, self.release = root / 'marker', root / 'release'
        self.env = {key: value for key, value in os.environ.items() if key not in ('SHIP_RUN_ID', 'SHIP_GATE_HELD', 'SHIP_DETACH')}
        self.env.update(
            {
                'SHIP_RUNS_DIR': str(self.runs),
                'SHIP_GATE_LOCK': str(root / 'state' / 'ship-gate.lock'),
                'SHIP_CAFFEINATE': 'true',
                'SHIP_GATE_POLL_SECONDS': '0.1',
                'SHIP_PROGRESS_FILE': str(root / 'progress.log'),
                'STEP_MARKER': str(self.marker),
                'STEP_RELEASE': str(self.release),
            }
        )
        (root / 'state').mkdir()
        self.procs = []

    def tearDown(self):
        # Nothing a test started is left running: release the steps, then stop any keeper still there.
        self.release.touch()
        for proc in self.procs:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
            for stream in (proc.stdout, proc.stderr):
                stream.close()
        for run in self.runs.glob('*/run.json') if self.runs.is_dir() else []:
            keeper = json.loads(run.read_text()).get('keeper')
            end = time.time() + 10
            while keeper and alive(keeper) and time.time() < end:
                time.sleep(0.05)
            if keeper and alive(keeper):
                os.kill(keeper, signal.SIGKILL)
        self.tmp.cleanup()

    def caller(self, argv=None, **env):
        """The step started as an agent's harness starts a command: a process group of its own that the harness can signal."""
        proc = subprocess.Popen(
            argv or [sys.executable, str(STEP)],
            cwd=self.tmp.name,
            env={**self.env, **env},
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        )
        self.procs.append(proc)
        return proc

    def wait_for(self, check, timeout=30):
        end = time.time() + timeout
        while time.time() < end:
            if check():
                return
            time.sleep(0.05)
        self.fail('timed out')

    def run_dir(self):
        self.wait_for(lambda: any(self.runs.glob('*/run.json')))
        return next(self.runs.glob('*/run.json')).parent

    def keeper(self, run):
        self.wait_for(lambda: 'keeper' in json.loads((run / 'run.json').read_text()))
        return json.loads((run / 'run.json').read_text())

    def ship_wait(self, run_id=None):
        return subprocess.run(
            [str(SHIP), 'wait', *([run_id] if run_id else [])],
            check=False,
            cwd=self.tmp.name,
            env=self.env,
            text=True,
            capture_output=True,
            timeout=60,
        )


def alive(pid):
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    return True


def ppid(pid):
    return int(subprocess.run(['ps', '-o', 'ppid=', '-p', str(pid)], check=False, capture_output=True, text=True).stdout.strip() or 0)


class Detached(DetachCase):
    def test_the_caller_gets_the_runs_output_and_exit_code(self):
        self.release.touch()
        proc = self.caller()
        out, err = proc.communicate(timeout=60)
        self.assertEqual(proc.returncode, 7, err)
        self.assertEqual(out, 'out line\ndone\n')
        self.assertIn('err line', err)
        self.assertIn('ship: running detached as', err)
        run = self.run_dir()
        self.assertEqual(json.loads((run / 'exit.json').read_text())['code'], 7)
        # The run is in a session of its own, not the caller's.
        info = json.loads((run / 'run.json').read_text())
        self.assertEqual(info['caller'], proc.pid)
        self.assertNotEqual(info['keeper'], proc.pid)

    def test_the_run_outlives_its_caller_ended_as_an_app_restart_ends_it(self):
        for how in ('SIGHUP to the group', 'SIGTERM to the group', 'SIGKILL'):
            with self.subTest(how):
                for file in (self.marker, self.release):
                    file.unlink(missing_ok=True)
                proc = self.caller(STEP_CODE='5')
                self.wait_for(self.marker.exists)
                run = max(self.runs.glob('*/run.json'), key=lambda p: p.stat().st_mtime).parent
                info = self.keeper(run)
                if how == 'SIGKILL':
                    proc.kill()
                else:
                    os.killpg(proc.pid, signal.SIGHUP if 'HUP' in how else signal.SIGTERM)
                proc.wait(timeout=10)
                self.assertNotEqual(proc.returncode, 0)
                # The caller is gone; the run and its keeper are not, and the keeper now belongs to launchd.
                self.assertTrue(alive(info['pid']) and alive(info['keeper']))
                keeper = info['keeper']
                self.wait_for(lambda keeper=keeper: ppid(keeper) == 1)
                self.release.touch()
                done = self.ship_wait(run.name)
                self.assertEqual(done.returncode, 5, done.stderr)
                self.assertEqual(done.stdout, 'out line\ndone\n')
                self.assertIn('err line', done.stderr)
                self.assertEqual(json.loads((run / 'exit.json').read_text())['code'], 5)

    def test_ship_wait_without_an_id_follows_the_latest_run_from_this_folder_and_ship_runs_lists_it(self):
        proc = self.caller()
        self.wait_for(self.marker.exists)
        proc.kill()
        proc.wait()
        self.release.touch()
        done = self.ship_wait()
        self.assertEqual(done.returncode, 7, done.stderr)
        listed = subprocess.run([str(SHIP), 'runs', '--json'], check=False, cwd=self.tmp.name, env=self.env, text=True, capture_output=True)
        rows = json.loads(listed.stdout)
        self.assertEqual([(row['name'], row['state']) for row in rows], [('test step', 'exit 7')])

    def test_ctrl_c_at_the_caller_stops_the_run(self):
        proc = self.caller()
        self.wait_for(self.marker.exists)
        run = self.run_dir()
        info = self.keeper(run)
        proc.send_signal(signal.SIGINT)
        proc.wait(timeout=30)
        self.assertEqual(proc.returncode, 128 + signal.SIGINT)
        self.wait_for(lambda: not alive(info['pid']))
        self.assertEqual(json.loads((run / 'exit.json').read_text())['code'], 128 + signal.SIGINT)

    def test_a_run_whose_keeper_was_killed_says_so_instead_of_waiting_forever(self):
        proc = self.caller()
        self.wait_for(self.marker.exists)
        run = self.run_dir()
        info = self.keeper(run)
        proc.kill()
        proc.wait()
        os.kill(info['keeper'], signal.SIGKILL)
        os.kill(info['pid'], signal.SIGKILL)
        done = self.ship_wait(run.name)
        self.assertEqual(done.returncode, 1)
        self.assertIn('ended without a result', done.stderr)

    def test_a_step_inside_a_run_or_a_held_gate_runs_in_place(self):
        self.release.touch()
        for env in ({'SHIP_RUN_ID': 'outer'}, {'SHIP_GATE_HELD': '1'}, {'SHIP_DETACH': '0'}):
            with self.subTest(env):
                proc = self.caller(**env)
                out, err = proc.communicate(timeout=30)
                self.assertEqual((proc.returncode, out), (7, 'out line\ndone\n'), err)
                self.assertEqual(self.marker.read_text(), str(proc.pid))
                self.assertFalse(self.runs.exists())


class DetachedGateRun(DetachCase):
    """`ship gate-run` from a session: detached, in the machine's gate, and counted once by gate-census."""

    def test_a_detached_gate_run_survives_its_caller_and_the_census_counts_it_once_in_the_gate(self):
        marker = 'detach-census-marker'
        script = f': {marker}; echo started > {self.marker}; while [ ! -e {self.release} ]; do sleep 0.05; done; echo passed'
        proc = self.caller([str(SHIP), 'gate-run', '--label', 'detach test', '--', 'sh', '-c', script])
        self.wait_for(self.marker.exists)
        run = self.run_dir()
        census = subprocess.run([str(CENSUS), '--json', '--pattern', marker], check=False, env=self.env, text=True, capture_output=True)
        state = json.loads(census.stdout)
        mine = [gate for gate in state['running'] if any(marker in work['command'] for work in gate['work'])]
        self.assertEqual([gate['state'] for gate in mine], ['in gate'], state)
        self.assertFalse([tree for tree in state['duplicates'] if tree and tree.startswith(str(Path(self.tmp.name).resolve()))], state)
        os.killpg(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
        self.release.touch()
        done = self.ship_wait(run.name)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, 'passed\n')


if __name__ == '__main__':
    unittest.main()
