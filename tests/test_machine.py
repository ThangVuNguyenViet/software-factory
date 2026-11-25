"""The disk floor of bin/machine disk-report, against a fake `df`, and the capacity thresholds."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / 'libexec'))
import machine

GIB = 1024**3
NOW = '2026-11-12T10:00:00+00:00'

FAKE_AO = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    state = json.load(open(os.environ['FAKE_AO_STATE']))
    args = sys.argv[1:]
    state.setdefault('calls', []).append(args)
    if args[:2] == ['session', 'cleanup']:
        state['cleanupStdin'] = sys.stdin.read()
        print('Cleaned 2 sessions')
    elif args[:2] == ['session', 'kill']:
        print('Killed ' + args[2])
    elif args[:2] == ['project', 'get']:
        project = state['projects'].get(args[2])
        if not project:
            sys.exit('no project')
        print(json.dumps({'status': 'ok', 'project': project}))
    elif args[:2] == ['session', 'top']:
        print(json.dumps({'data': state['sessions']}))
    elif args[:2] == ['session', 'ls']:
        print(json.dumps({'data': state['sessions'] + state.get('terminated', [])}))
    else:
        sys.exit('fake ao: unexpected ' + ' '.join(args))
    json.dump(state, open(os.environ['FAKE_AO_STATE'], 'w'))
    """
)


def worker(sid, project='hackathon', state='active', last=NOW, unpushed=0, prs=(), status=None, rss=300 * 2**20, kind='worker'):
    return {
        'id': sid, 'projectId': project, 'kind': kind, 'status': status or ('working' if state == 'active' else 'idle'),
        'isTerminated': status in ('terminated', 'killed'), 'activity': {'state': state, 'lastActivityAt': last},
        'branchState': {'commits': 1, 'unpushed': unpushed}, 'prs': list(prs), 'rssBytes': rss,
    }  # fmt: skip


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='capacity-test-')).resolve()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.project = self.root / 'hackathon'
        self.project.mkdir()
        self.env = {
            **os.environ,
            'HOME': str(self.root),
            'AO': str(self.tool('ao', FAKE_AO)),
            'SF_HARNESS': 'ao',
            'FAKE_AO_STATE': str(self.root / 'ao.json'),
            'AO_DATA_DIR': str(self.root / 'ao-data'),
            'CAPACITY_SYSCTL': str(self.root / 'bin' / 'sysctl'),
            'CAPACITY_DF': str(self.root / 'bin' / 'df'),
            'CAPACITY_WORKSPACE': str(self.root),
            'PYTHONDONTWRITEBYTECODE': '1',
        }
        for name in ('AO_SESSION_ID', 'CLAUDECODE'):
            self.env.pop(name, None)
        self.sessions([])
        self.machine(pressure=1, swap=(1000, 8192), free_gib=200)

    def tool(self, name, source):
        path = self.bin / name
        path.write_text(source)
        path.chmod(0o755)
        return path

    def sessions(self, sessions, ship=None):
        projects = {'hackathon': {'id': 'hackathon', 'path': str(self.project)}}
        (self.root / 'ao.json').write_text(json.dumps({'projects': projects, 'sessions': sessions}))
        if ship is not None:
            (self.project / 'ship.json').write_text(json.dumps(ship))

    def machine(self, pressure, swap, free_gib):
        used, total = swap
        self.tool(
            'sysctl',
            '#!/bin/sh\ncase "$2" in\n'
            f'  kern.memorystatus_vm_pressure_level) echo {pressure} ;;\n'
            f'  vm.swapusage) echo "total = {total:.2f}M  used = {used:.2f}M  free = {total - used:.2f}M  (encrypted)" ;;\n'
            'esac\n',
        )
        kib = int(free_gib * 1024 * 1024)
        self.tool('df', f'#!/bin/sh\necho "Filesystem 1024-blocks Used Available Capacity Mounted"\necho "/dev/x 999999999 1 {kib} 1% /"\n')

    def run_bin(self, name, *args, ok=None):
        result = subprocess.run([str(ROOT / 'bin' / name), *args], env=self.env, capture_output=True, text=True, timeout=60, check=False)
        if ok is not None:
            self.assertEqual(result.returncode, ok, result.stdout + result.stderr)
        return result


class PreviewServers(Fixture):
    """A preview server left by an exited gate, capture or test run: bin/ship gate-census lists it."""

    def test_the_census_lists_leftover_previews_and_does_not_fail_for_them(self):
        self.env['CAPACITY_PREVIEW_PATTERNS'] = 'serve-studio-preview[.]mjs'
        ps = self.root / 'census-ps'
        ps.write_text(
            '#!/bin/sh\ncat <<EOF\n'
            '  701     1 10:20:00 node /w/recommendation-module/scripts/serve-studio-preview.mjs /tmp/a.json\n'
            '  703   201 10:00:00 node /w/recommendation-module/scripts/serve-studio-preview.mjs /tmp/b.json\n'
            '  201     1 10:00:00 node vitest\nEOF\n'
        )
        ps.chmod(0o755)
        env = {**self.env, 'SHIP_PS': str(ps), 'SHIP_GATE_LOCK': str(self.root / 'gate.lock'), 'SHIP_GATE_HEAVY': 'nothing-heavy-here'}
        result = subprocess.run(
            [str(ROOT / 'libexec/gate-census'), '--json'], env=env, capture_output=True, text=True, timeout=60, check=False
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual([p['pid'] for p in json.loads(result.stdout)['leftoverPreviews']], [701])


class DiskFloor(Fixture):
    def test_alerts_and_exits_3_below_the_floor(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=9.5)
        result = self.run_bin('disk-report', '--root', str(self.root / 'none'), '--top', '1', ok=3)
        first = result.stdout.splitlines()[0]
        self.assertTrue(first.startswith('DISK FLOOR ALERT: 9.5 GiB free'), first)
        self.assertIn('below the 10 GiB floor', first)
        self.assertIn('bin/machine worktree-sweep --apply', first)

    def test_quiet_above_the_floor_and_the_floor_comes_from_ship_json_or_the_flag(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=12)
        self.assertIn('Free disk: 12.0 GiB', self.run_bin('disk-report', '--root', str(self.root / 'none'), ok=0).stdout)
        self.sessions([], ship={'capacity': {'diskFloorGiB': 20}})
        self.run_bin('disk-report', '--root', str(self.root / 'none'), '--project', 'hackathon', ok=3)
        self.run_bin('disk-report', '--root', str(self.root / 'none'), '--floor', '5', ok=0)
        found = json.loads(self.run_bin('disk-report', '--root', str(self.root / 'none'), '--json', '--floor', '15', ok=3).stdout)
        self.assertTrue(found['floor']['below'])


class Thresholds(unittest.TestCase):
    def test_defaults(self):
        self.assertEqual(
            machine.DEFAULTS,
            {
                'softDiskGiB': 25,
                'softSwapPercent': 85,
                'hardDiskGiB': 10,
                'hardSwapPercent': 95,
                'maxWorktrees': 15,
                'diskFloorGiB': 10,
            },
        )


if __name__ == '__main__':
    unittest.main()
