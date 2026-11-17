"""`ship gate-postgres`: one shared Postgres 16 server with a throwaway database per run (sf#223), on a temporary folder and port."""

import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STEP = ROOT / 'libexec' / 'gate-postgres'
FOLDERS = ['/opt/homebrew/opt/postgresql@16/bin', '/usr/local/opt/postgresql@16/bin', '/usr/lib/postgresql/16/bin']
BIN = next((folder for folder in FOLDERS if Path(folder, 'initdb').exists()), None)


def free_port():
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@unittest.skipUnless(BIN, 'needs Postgres 16')
class GatePostgres(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = {**os.environ, 'SHIP_GATE_PG_DIR': self.tmp.name, 'SHIP_GATE_PG_PORT': str(free_port()), 'SHIP_GATE_PG_BIN': BIN}

    def tearDown(self):
        subprocess.run([str(STEP), 'sweep'], env=self.env, capture_output=True, check=False)
        subprocess.run([str(STEP), 'stop'], env=self.env, capture_output=True, check=False)
        self.tmp.cleanup()

    def step(self, *args, check=True):
        done = subprocess.run([str(STEP), *args], env=self.env, capture_output=True, text=True, check=False)
        if check:
            self.assertEqual(done.returncode, 0, done.stderr)
        return done

    def psql(self, url, statement):
        return subprocess.run([f'{BIN}/psql', url, '-At', '-c', statement], capture_output=True, text=True, check=True).stdout.strip()

    def status(self):
        return json.loads(self.step('status', '--json').stdout)

    def test_two_runs_get_their_own_database_on_one_server(self):
        first = self.step('create', '--owner', str(os.getpid())).stdout.strip()
        second = self.step('create', '--owner', str(os.getpid())).stdout.strip()
        self.assertNotEqual(first, second)
        self.assertEqual(first.rsplit(':', 1)[1].split('/')[0], second.rsplit(':', 1)[1].split('/')[0])
        self.psql(first, 'CREATE TABLE t (x int); INSERT INTO t VALUES (1)')
        # The second run sees none of the first run's tables.
        self.assertEqual(self.psql(second, "SELECT count(*) FROM pg_tables WHERE tablename = 't'"), '0')
        self.assertEqual(len(self.status()['databases']), 2)

    def test_drop_removes_the_database_even_with_a_session_open(self):
        url = self.step('create', '--owner', str(os.getpid())).stdout.strip()
        session = subprocess.Popen([f'{BIN}/psql', url, '-c', 'SELECT pg_sleep(30)'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            self.step('drop', url)
        finally:
            session.kill()
            session.wait()
        self.assertEqual(self.status()['databases'], [])

    def test_a_database_whose_owner_ended_is_swept_by_the_next_create(self):
        gone = subprocess.Popen([sys.executable, '-c', 'pass'])
        gone.wait()
        self.step('create', '--owner', str(gone.pid))
        self.step('create', '--owner', str(os.getpid()))
        owners = [db['pid'] for db in self.status()['databases']]
        self.assertEqual(owners, [os.getpid()])

    def test_stop_refuses_while_a_live_run_holds_a_database(self):
        self.step('create', '--owner', str(os.getpid()))
        self.assertEqual(self.step('stop', check=False).returncode, 1)
        self.assertTrue(self.status()['running'])

    def test_only_gate_databases_can_be_dropped(self):
        self.step('create', '--owner', str(os.getpid()))
        done = self.step('drop', 'postgres', check=False)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('not a gate database', done.stderr)


if __name__ == '__main__':
    unittest.main()
