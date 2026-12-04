"""bin/heavy: a per-machine slot queue of OS file locks; waits over the slot count, frees a slot when a job dies, runs at nice 10."""

import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HEAVY = Path(__file__).resolve().parent.parent / 'bin' / 'heavy'


class Heavy(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.env = {**os.environ, 'HEAVY_DIR': self.dir, 'HEAVY_SLOTS': '1'}
        self.procs = []
        self.addCleanup(self.reap)

    def reap(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()

    def heavy(self, name, *cmd, **kw):
        p = subprocess.Popen([sys.executable, str(HEAVY), name, '--', *cmd], env=self.env, text=True, **kw)
        self.procs.append(p)
        return p

    def wait_for(self, path, timeout=10):
        end = time.time() + timeout
        while not os.path.exists(path):
            self.assertLess(time.time(), end, f'{path} never appeared')
            time.sleep(0.05)

    def test_second_job_waits_then_runs(self):
        marker = os.path.join(self.dir, 'a-started')
        a = self.heavy('a', 'sh', '-c', f'touch {marker}; sleep 1')
        self.wait_for(marker)
        b_out = os.path.join(self.dir, 'b-ran')
        t0 = time.time()
        b = self.heavy('b', 'touch', b_out)
        time.sleep(0.4)
        self.assertFalse(os.path.exists(b_out), 'b ran while the only slot was taken')
        self.assertEqual(b.wait(10), 0)
        self.assertTrue(os.path.exists(b_out))
        self.assertGreaterEqual(time.time() - t0, 0.5)
        self.assertEqual(a.wait(10), 0)

    def test_two_slots_run_together(self):
        self.env['HEAVY_SLOTS'] = '2'
        marker = os.path.join(self.dir, 'a-started')
        self.heavy('a', 'sh', '-c', f'touch {marker}; sleep 5')
        self.wait_for(marker)
        b = self.heavy('b', 'true')
        self.assertEqual(b.wait(3), 0)

    def test_killed_job_frees_its_slot(self):
        pidfile = os.path.join(self.dir, 'pid')
        a = self.heavy('a', 'sh', '-c', f'echo $$ > {pidfile}; sleep 60')
        self.wait_for(pidfile)
        time.sleep(0.1)
        os.kill(int(Path(pidfile).read_text()), signal.SIGKILL)
        a.wait(10)
        b = self.heavy('b', 'true')
        self.assertEqual(b.wait(5), 0)

    def test_killing_heavy_itself_frees_the_slot(self):
        pidfile = os.path.join(self.dir, 'pid')
        a = self.heavy('a', 'sh', '-c', f'echo $$ > {pidfile}; sleep 60')
        self.wait_for(pidfile)
        a.send_signal(signal.SIGTERM)
        a.wait(10)
        b = self.heavy('b', 'true')
        self.assertEqual(b.wait(5), 0)

    def test_command_and_children_run_at_nice_10(self):
        out = os.path.join(self.dir, 'nice')
        p = self.heavy('a', 'sh', '-c', f'(ps -o ni= -p $$ > {out}.child); ps -o ni= -p $$ > {out}')
        self.assertEqual(p.wait(10), 0)
        self.assertEqual(Path(out).read_text().strip(), '10')
        self.assertEqual(Path(out + '.child').read_text().strip(), '10')

    def test_exit_code_passes_through(self):
        self.assertEqual(self.heavy('a', 'sh', '-c', 'exit 7').wait(10), 7)

    def test_usage(self):
        p = subprocess.run([sys.executable, str(HEAVY), 'a'], env=self.env, capture_output=True)
        self.assertEqual(p.returncode, 2)


if __name__ == '__main__':
    unittest.main()
