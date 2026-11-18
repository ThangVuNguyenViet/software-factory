"""bin/machine disk-report sizes AO worktrees, AO data, caches, Docker and the pnpm store, and changes nothing. HOME and AO_DATA_DIR move to a temporary folder."""

import json
import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / 'libexec' / 'disk-report'


class DiskReport(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='disk-report-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.data = self.root / '.ao/data'
        self.workspace = self.root / 'Workspace'
        fake = self.root / 'bin'
        fake.mkdir()
        self.calls = self.root / 'calls'
        self.store = self.root / 'store'
        self.tool(fake / 'pnpm', f'echo "pnpm $*" >> {self.calls}\n[ "$1 $2" = "store path" ] && echo {self.store}\n')
        self.tool(
            fake / 'docker', f'echo "docker $*" >> {self.calls}\necho \'{{"Type":"Build Cache","Size":"3GB","Reclaimable":"1GB"}}\'\n'
        )
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'AO_DATA_DIR': str(self.data),
            'PATH': f'{fake}:/usr/bin:/bin',
            'PYTHONDONTWRITEBYTECODE': '1',
        }
        self.write(self.data / 'worktrees/repo/repo-1/node_modules/pkg/index.js', 200_000)
        self.write(self.data / 'worktrees/repo/repo-1/src.txt', 50_000)
        self.write(self.data / 'worktrees/repo/repo-2/src.txt', 10_000)
        self.write(self.data / 'harnesses/pi/bin', 300_000)
        self.write(self.data / 'ao.db', 100_000)
        self.write(self.workspace / 'app/node_modules/a/node_modules/b/x.js', 400_000)
        self.write(self.workspace / 'app/packages/web/build/out.js', 100_000)
        self.write(self.workspace / 'app/src/main.dart', 1_000)
        self.write(self.store / 'v10/files/00/blob', 70_000)

    def tool(self, path, body):
        path.write_text(f'#!/bin/sh\n{body}')
        path.chmod(path.stat().st_mode | stat.S_IEXEC)

    def write(self, path, size):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(os.urandom(size))

    def run_report(self, *arguments):
        # --floor 0: the Mac's own free disk never fails these tests; bin/disk-report exits 3 below the floor.
        command = [str(REPORT), '--root', str(self.workspace), '--floor', '0', *arguments]
        return subprocess.run(command, text=True, capture_output=True, env=self.env, check=True).stdout

    def snapshot(self):
        return sorted((str(p), p.stat().st_size) for p in self.root.rglob('*') if p.is_file() and p != self.calls)

    def test_every_category_is_sized(self):
        found = json.loads(self.run_report('--json'))
        [repo] = found['ao_worktrees']
        self.assertEqual((repo['name'], repo['worktrees']), ('repo', 2))
        self.assertGreaterEqual(repo['bytes'], 260_000)
        self.assertGreaterEqual(repo['caches'], 200_000)
        self.assertLess(repo['caches'], repo['bytes'])
        self.assertEqual({row['name'] for row in found['ao_data']}, {'harnesses', 'ao.db'})
        [app] = found['caches']
        self.assertEqual((app['name'], app['folders']), ('app', 2))
        self.assertGreaterEqual(app['bytes'], 500_000)
        self.assertEqual(found['docker'][-1], {'name': 'docker Build Cache', 'size': '3GB', 'reclaimable': '1GB'})
        self.assertEqual(found['pnpm_store'][0]['name'], str(self.store))
        self.assertGreaterEqual(found['pnpm_store'][0]['bytes'], 70_000)

    def test_caches_inside_ao_worktrees_are_counted_once_under_ao(self):
        os.symlink(self.data, self.workspace / 'ao-link')
        found = json.loads(self.run_report('--json', '--root', str(self.root)))
        self.assertEqual({row['name'] for row in found['caches']}, {'Workspace'})

    def test_it_reads_only(self):
        before = self.snapshot()
        output = self.run_report()
        self.assertEqual(self.snapshot(), before)
        self.assertEqual(self.calls.read_text().splitlines(), ['docker system df --format {{json .}}', 'pnpm store path'])
        for title in ('AO worktrees', 'AO data', 'Caches', 'Docker', 'pnpm store'):
            self.assertIn(title, output)

    def test_missing_tools_and_folders_leave_their_rows_empty(self):
        self.env['PATH'] = '/usr/bin:/bin'
        self.env['AO_DATA_DIR'] = str(self.root / 'nowhere')
        found = json.loads(self.run_report('--json'))
        self.assertEqual((found['ao_worktrees'], found['ao_data'], found['pnpm_store']), ([], [], []))


if __name__ == '__main__':
    unittest.main()
