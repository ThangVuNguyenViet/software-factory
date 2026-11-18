"""bin/loop orchestrator-status: the orchestrator's one status call is short by construction and built on factory-status.

AO, ao.db and factory-status are fakes; nothing here calls GitHub.
"""

import importlib.machinery
import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / 'libexec' / 'orchestrator-status'


def load():
    loader = importlib.machinery.SourceFileLoader('orchestrator_status', str(SCRIPT))
    spec = importlib.util.spec_from_loader('orchestrator_status', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


status = load()
NOW = 1_800_000_000
ISO_NOW = '2027-01-15T08:00:00Z'
HEAD = 'a' * 40


def session(sid, project='app', st='working', activity='active', prs=(), name='Fix the login form', at=ISO_NOW, **extra):
    return {
        'id': sid,
        'projectId': project,
        'role': 'worker',
        'status': st,
        'activity': activity,
        'displayName': name,
        'prs': [{'number': n} for n in prs],
        'isTerminated': False,
        'lastActivityAt': at,
        **extra,
    }


def row(number, project='app', state='OPEN', head=HEAD, stale=False, age=10):
    return {
        'project': project,
        'number': number,
        'state': state,
        'head': head,
        'merge_state': 'CLEAN',
        'checks': 'SUCCESS',
        'age_seconds': age,
        'stale': stale,
    }


def report(rows, problems=()):
    return {'fetched_at': '2027-01-15T07:59:50Z', 'stale_after_seconds': 120, 'rows': rows, 'problems': list(problems)}


class Lines(unittest.TestCase):
    def test_one_line_per_live_worker_and_per_open_pr(self):
        sessions = [
            session('app-1', prs=[7]),
            session('app-2', st='exited'),
            session('app-3', st='merged'),
            session('app-4', isTerminated=True),
        ]
        rows = [row(7), row(8, state='MERGED'), row(9, state='DRAFT', head='b' * 40)]
        lines, code = status.build(now=NOW, sessions=sessions, reports={'app-1': (NOW - 300, 'checkpoint')}, status=report(rows))
        self.assertEqual(code, 0)
        self.assertIn('fetched_at 2027-01-15T07:59:50Z', lines[0])
        self.assertNotIn('STALE', lines[0])
        self.assertEqual(lines[1], 'app')
        self.assertEqual(lines[2], '  W app-1 working/active "Fix the login form" PR #7@aaaaaaa report 5m checkpoint')
        self.assertEqual(lines[3], f'  PR #7 OPEN {HEAD} CLEAN SUCCESS fetched 10s')
        self.assertEqual(lines[4], f'  PR #9 DRAFT {"b" * 40} CLEAN SUCCESS fetched 10s')
        self.assertEqual(len(lines), 5, 'exited, merged and terminated workers and merged PRs have no line')

    def test_stale_rows_and_factory_status_problems_are_marked(self):
        lines, code = status.build(
            now=NOW, sessions=[], reports={}, status=report([row(7, stale=True, age=400)], ['app: o/r could not be read'])
        )
        self.assertEqual(code, 3)
        self.assertTrue(lines[0].endswith('STALE'))
        self.assertIn('! app: o/r could not be read', lines)
        self.assertTrue(any(line.endswith('fetched 400s STALE') for line in lines))

    def test_without_factory_status_it_says_so_and_is_stale(self):
        lines, code = status.build(
            now=NOW, sessions=[session('app-1')], reports={}, status=None, problem='factory-status is not in this checkout'
        )
        self.assertEqual(code, 3)
        self.assertIn('! factory-status is not in this checkout', lines)
        self.assertIn('  W app-1', lines[3])

    def test_project_filter(self):
        sessions = [session('app-1'), session('web-1', project='web')]
        lines, _ = status.build(only=('web',), now=NOW, sessions=sessions, reports={}, status=report([row(7), row(3, project='web')]))
        self.assertEqual([line for line in lines if not line.startswith(' ')][1:], ['web'])
        self.assertTrue(any('PR #3' in line for line in lines))
        self.assertFalse(any('PR #7' in line or 'app-1' in line for line in lines))


class ShortByConstruction(unittest.TestCase):
    def big(self):
        sessions, rows = [], []
        for p in range(6):
            for i in range(40):
                sessions.append(session(f'p{p}-{i}', project=f'p{p}', name='x' * 300, prs=list(range(i * 3, i * 3 + 3))))
            rows += [row(n, project=f'p{p}') for n in range(30)]
        return sessions, rows

    def test_total_lines_and_every_project_are_capped(self):
        sessions, rows = self.big()
        lines, _ = status.build(now=NOW, sessions=sessions, reports={}, status=report(rows))
        text = '\n'.join(lines)
        self.assertLessEqual(len(text), status.TOTAL)
        self.assertLess(status.TOTAL, 2500, 'under the Pi guard cut, so the orchestrator never sees a cut status')
        self.assertTrue(all(len(line) <= status.LINE for line in lines))
        for p in range(6):
            self.assertIn(f'p{p}', lines, 'every project keeps its name line')
            self.assertTrue(any(line.startswith(f'  W p{p}-') for line in lines), 'and at least one of its lines')
            self.assertTrue(any(f'--project p{p})' in line for line in lines), 'and says what was cut')

    def test_per_project_caps(self):
        sessions, rows = self.big()
        lines, _ = status.build(only=('p0',), now=NOW, sessions=sessions, reports={}, status=report(rows))
        self.assertLessEqual(sum(line.startswith('  W ') for line in lines), status.WORKERS)
        self.assertLessEqual(sum(line.startswith('  PR ') for line in lines), status.PRS)
        self.assertIn(f'  +{40 - status.WORKERS} more workers, 0 idle over 24h (orchestrator-status --project p0)', lines)

    def test_idle_workers_older_than_the_window_are_counted_not_listed(self):
        old = '2026-12-01T00:00:00Z'
        sessions = [
            session('app-1', activity='idle', at=old),
            session('app-2', activity='active', at=old),
            session('app-3', activity='idle'),
        ]
        lines, _ = status.build(now=NOW, sessions=sessions, reports={}, status=report([]))
        self.assertFalse(any('app-1' in line for line in lines))
        self.assertTrue(any('app-2' in line for line in lines), 'an active worker is always listed')
        self.assertTrue(any('app-3' in line for line in lines))
        self.assertIn('  +0 more workers, 1 idle over 24h (orchestrator-status --project app)', lines)


class Sources(unittest.TestCase):
    def test_last_report_per_session_from_a_read_only_ao_db(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'ao.db'
            with sqlite3.connect(db) as conn:
                conn.execute('create table reports (session_id text, created_at timestamp, state text)')
                conn.executemany(
                    'insert into reports values (?, ?, ?)',
                    [
                        ('app-1', '2026-11-12 08:36:22.306489 +0000 UTC', 'checkpoint'),
                        ('app-1', '2026-11-12 09:00:00.000000 +0000 UTC', 'done'),
                        ('app-2', '2026-11-12 07:00:00 +0000 UTC', ''),
                    ],
                )
            found = status.last_reports(db)
            self.assertEqual(found['app-1'][1], 'done')
            self.assertEqual(found['app-1'][0], status.parse_time('2026-11-12T09:00:00Z'))
            self.assertEqual(found['app-2'][1], 'information')
            self.assertEqual(status.last_reports(Path(tmp) / 'missing.db'), {})

    def test_cli_reads_factory_status_json_and_ao(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_ao = Path(tmp) / 'ao'
            fake_ao.write_text('#!/bin/sh\ncat <<EOF\n' + json.dumps({'data': [session('app-1', prs=[7])]}) + '\nEOF\n')
            fake_fs = Path(tmp) / 'factory-status'
            log = Path(tmp) / 'fs.log'
            fake_fs.write_text(f'#!/bin/sh\necho "$@" > {log}\ncat <<EOF\n' + json.dumps(report([row(7)])) + '\nEOF\n')
            for f in (fake_ao, fake_fs):
                f.chmod(0o755)
            env = {**os.environ, 'AO': str(fake_ao), 'FACTORY_STATUS': str(fake_fs), 'AO_DATA_DIR': tmp}
            done = subprocess.run([sys.executable, str(SCRIPT), '--project', 'app'], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(log.read_text().split(), ['--json', '--hours', '0', '--project', 'app'])
            self.assertIn('  W app-1 working/active "Fix the login form" PR #7@aaaaaaa report -', done.stdout)
            self.assertIn(f'  PR #7 OPEN {HEAD} CLEAN SUCCESS fetched 10s', done.stdout)

    def test_ao_unreadable_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake_ao = Path(tmp) / 'ao'
            fake_ao.write_text('#!/bin/sh\necho down >&2\nexit 1\n')
            fake_ao.chmod(0o755)
            env = {**os.environ, 'AO': str(fake_ao), 'FACTORY_STATUS': '/nonexistent'}
            done = subprocess.run([sys.executable, str(SCRIPT)], env=env, text=True, capture_output=True, check=False)
            self.assertEqual(done.returncode, 2)
            self.assertIn('ao session ls failed', done.stderr)


if __name__ == '__main__':
    unittest.main()
