"""The disk floor of bin/machine disk-report, bin/machine cleanup and bin/machine prune-worktrees, against a fake ao, sysctl and df in a temporary folder."""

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


class Worktrees(Fixture):
    """bin/machine prune-worktrees."""

    def setUp(self):
        super().setUp()
        self.trees = Path(self.env['AO_DATA_DIR']) / 'worktrees' / 'hackathon'
        self.archive_log = self.root / 'archived'
        self.env['SESSION_ARCHIVE'] = str(
            self.tool('session-archive', f'#!/bin/sh\necho "$@" >> {self.archive_log}\necho \'{{"action":"archived","reason":"ok"}}\'\n')
        )

    def tree(self, name, dirty=False, unpushed=False):
        path = self.trees / name
        path.mkdir(parents=True)
        run = lambda *a: subprocess.run(['git', '-C', str(path), *a], capture_output=True, check=True)
        run('init', '-q', '-b', 'main')
        run('-c', 'user.name=t', '-c', 'user.email=t@t', 'commit', '-q', '--allow-empty', '-m', 'c')
        if not unpushed:
            run('update-ref', 'refs/remotes/origin/main', 'HEAD')
        if dirty:
            (path / 'notes.txt').write_text('x')
        return path

    def setup_sessions(self):
        self.tree('hackathon-1')
        self.tree('hackathon-2', dirty=True)
        self.tree('hackathon-3', unpushed=True)
        self.tree('hackathon-4')
        self.tree('hackathon-5')
        self.tree('stray-9')
        self.sessions([
            worker('hackathon-1', status='exited', state='exited'),
            worker('hackathon-2', status='terminated', state='exited'),
            worker('hackathon-3', status='exited', state='exited'),
            worker('hackathon-4', state='idle'),
            worker('hackathon-5'),
        ])  # fmt: skip

    def test_dry_run_lists_exited_and_terminated_sessions_and_changes_nothing(self):
        self.setup_sessions()
        rows = {r['session']: r for r in json.loads(self.run_bin('prune-worktrees', '--project', 'hackathon', '--json', ok=0).stdout)}
        self.assertEqual(rows['hackathon-1']['action'], 'clean and pushed')
        self.assertEqual(rows['hackathon-2']['action'], 'rescue first')
        self.assertIn('1 uncommitted', rows['hackathon-2']['detail'])
        self.assertEqual(rows['hackathon-3']['action'], 'rescue first')
        self.assertIn('1 commit(s) on no remote branch', rows['hackathon-3']['detail'])
        self.assertEqual(rows['hackathon-4']['action'], 'live, left alone')
        self.assertEqual(rows['hackathon-5']['action'], 'live, left alone')
        self.assertEqual(rows['stray-9']['action'], 'left')
        self.assertFalse(self.archive_log.exists())

    def test_apply_archives_through_session_archive_never_a_live_session_then_runs_cleanup(self):
        self.setup_sessions()
        self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertEqual(
            sorted(self.archive_log.read_text().splitlines()),
            ['--apply --json hackathon-1', '--apply --json hackathon-2', '--apply --json hackathon-3'],
            'the archive rescues the dirty and unpushed ones first; live and unlisted ones are never passed',
        )
        calls = json.loads((self.root / 'ao.json').read_text())['calls']
        self.assertIn(['session', 'cleanup', '--project', 'hackathon'], calls)
        self.assertEqual(json.loads((self.root / 'ao.json').read_text())['cleanupStdin'], 'yes\n')

    def test_a_held_worktree_of_an_exited_session_is_never_archived_even_with_apply(self):
        self.setup_sessions()
        held_path = str(self.trees / 'hackathon-3')
        hold = ['hackathon-1', {'path': held_path, 'reason': 'leftovers saved as a patch; ticket 629 has not absorbed it'}]
        self.sessions(json.loads((self.root / 'ao.json').read_text())['sessions'], ship={'capacity': {'holdWorktrees': hold}})
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertEqual(self.archive_log.read_text().splitlines(), ['--apply --json hackathon-2'], 'only the unheld exited session')
        self.assertRegex(result.stdout, r'hackathon-1 +exited +HELD \(held in ship.json\)')
        self.assertRegex(result.stdout, r'hackathon-3 +exited +HELD \(leftovers saved as a patch; ticket 629 has not absorbed it\)')
        self.assertTrue((self.trees / 'hackathon-1').exists())
        self.assertTrue((self.trees / 'hackathon-3').exists())

    def test_a_held_terminated_worktree_stops_ao_session_cleanup_for_its_project(self):
        self.setup_sessions()
        self.sessions(json.loads((self.root / 'ao.json').read_text())['sessions'], ship={'capacity': {'holdWorktrees': ['hackathon-2']}})
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=0)
        self.assertNotIn('hackathon-2', self.archive_log.read_text())
        self.assertNotIn(['session', 'cleanup', '--project', 'hackathon'], json.loads((self.root / 'ao.json').read_text())['calls'])
        self.assertIn('ao session cleanup not run for hackathon', result.stderr)

    def test_an_unreadable_hold_list_leaves_the_project_alone(self):
        self.setup_sessions()
        (self.project / 'ship.json').write_text('{"capacity": {"holdWorktrees": [3]}}')
        result = self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', ok=1)
        self.assertIn('hackathon left alone, its hold list cannot be read', result.stderr)
        self.assertFalse(self.archive_log.exists())

    def test_without_session_archive_nothing_is_archived(self):
        self.setup_sessions()
        self.env['SESSION_ARCHIVE'] = str(self.root / 'missing')
        rows = json.loads(self.run_bin('prune-worktrees', '--project', 'hackathon', '--apply', '--json', ok=0).stdout)
        self.assertEqual({r.get('outcome') for r in rows if r['action'] in ('clean and pushed', 'rescue first')}, {'skipped'})
        self.assertTrue((self.trees / 'hackathon-2').exists())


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


class Cleanup(Fixture):
    """bin/machine cleanup: the threshold-driven clean-up of the ship-fixes brief, item 13. One test per rule."""

    def setUp(self):
        super().setUp()
        self.cleanup_fixture()

    def cleanup_fixture(self):
        self.docker_log = self.root / 'docker-calls'
        self.env['CLEANUP_DOCKER'] = str(
            self.tool(
                'docker',
                (
                    f'#!/bin/sh\necho "$@" >> {self.docker_log}\n'
                    'case "$1" in ps) echo postgres:16; echo postgres:16; echo redis:7 ;; volume) echo braise_data; echo nestle-vn-objects ;; esac\n'
                ),
            )
        )
        old = '2026-11-12T07:00:00+00:00'
        merged, closed = {'number': 1, 'state': 'merged'}, {'number': 2, 'state': 'closed'}
        self.all_sessions = [
            worker('done-1', state='idle', last=old, prs=[merged]),
            worker('done-2', state='idle', last=old, prs=[merged, closed]),
            worker('open-pr', state='idle', last=old, prs=[merged, {'number': 3, 'state': 'open'}]),
            worker('draft-pr', state='idle', last=old, prs=[{'number': 4, 'state': 'draft'}]),
            worker('unpushed', state='idle', last=old, prs=[merged], unpushed=1),
            {**worker('unknown-push', state='idle', last=old, prs=[merged]), 'branchState': None},
            worker('running', state='active', prs=[merged]),
            worker('no-pr', state='idle', last=old),
            worker('orchestrator', state='idle', last=old, prs=[merged], kind='orchestrator'),
        ]
        self.sessions(self.all_sessions)

    def ao_calls(self):
        return json.loads((self.root / 'ao.json').read_text()).get('calls', [])

    def kills(self):
        return [c[2] for c in self.ao_calls() if c[:2] == ['session', 'kill']]

    def test_above_both_lines_it_changes_nothing(self):
        self.machine(pressure=1, swap=(8500, 10000), free_gib=25)
        result = self.run_bin('cleanup', '--apply', ok=0)
        self.assertIn('above both lines', result.stdout)
        self.assertEqual(self.kills(), [])
        self.assertNotIn(['session', 'cleanup'], self.ao_calls())

    def test_the_soft_line_is_under_25_gib_free_or_over_85_percent_swap(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=24.9)
        self.assertIn('SOFT LINE: 24.9 GiB free, under 25 GiB', self.run_bin('cleanup', ok=1).stdout)
        self.machine(pressure=1, swap=(8600, 10000), free_gib=100)
        self.assertIn('SOFT LINE: swap 86% used, over 85%', self.run_bin('cleanup', ok=1).stdout)

    def test_the_hard_line_is_under_10_gib_free_or_over_95_percent_swap(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=9.9)
        self.assertIn('HARD LINE: 9.9 GiB free, under 10 GiB', self.run_bin('cleanup', ok=3).stdout)
        self.machine(pressure=1, swap=(9600, 10000), free_gib=100)
        self.assertIn('HARD LINE: swap 96% used, over 95%', self.run_bin('cleanup', ok=3).stdout)

    def test_dry_run_is_the_default_and_ends_nothing(self):
        self.machine(pressure=1, swap=(9600, 10000), free_gib=5)
        result = self.run_bin('cleanup', ok=3)
        self.assertIn('2, would end', result.stdout)
        self.assertEqual(self.kills(), [])
        self.assertNotIn(['session', 'cleanup'], self.ao_calls())

    def test_only_idle_workers_with_every_pr_merged_or_closed_and_nothing_unpushed_are_ended(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        self.run_bin('cleanup', '--apply', ok=1)
        self.assertEqual(
            sorted(self.kills()),
            ['done-1', 'done-2'],
            'never an open or draft PR, unpushed or unknown work, a running session, no PR, or an orchestrator',
        )

    def test_at_a_line_it_runs_ao_session_cleanup_answering_yes(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        self.run_bin('cleanup', '--apply', ok=1)
        calls = self.ao_calls()
        self.assertEqual(calls[-1][:2], ['session', 'ls'], 'AO is read again after the clean-up for the report')
        self.assertIn(['session', 'cleanup'], calls)
        self.assertGreater(calls.index(['session', 'cleanup']), max(i for i, c in enumerate(calls) if c[:2] == ['session', 'kill']))
        self.assertEqual(json.loads((self.root / 'ao.json').read_text())['cleanupStdin'], 'yes\n')

    def test_a_workspace_cleanup_skips_is_reported_with_its_files_and_never_deleted(self):
        tree = Path(self.env['AO_DATA_DIR']) / 'worktrees' / 'hackathon' / 'hackathon-102'
        tree.mkdir(parents=True)
        subprocess.run(['git', 'init', '-q', str(tree)], check=True)
        (tree / '.claude').mkdir()
        (tree / '.claude' / 'settings.local.json').write_text('{}')
        state = json.loads((self.root / 'ao.json').read_text())
        state['terminated'] = [{**worker('hackathon-102'), 'isTerminated': True, 'status': 'terminated', 'activity': 'exited'}]
        (self.root / 'ao.json').write_text(json.dumps(state))
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn(f'hackathon-102  {tree}: .claude/settings.local.json', result.stdout)
        self.assertTrue((tree / '.claude' / 'settings.local.json').exists())

    def test_docker_images_in_use_and_volumes_are_reported_and_never_deleted(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=5)
        result = self.run_bin('cleanup', '--apply', ok=3)
        self.assertIn('Docker images in use (never deleted): postgres:16, redis:7', result.stdout)
        self.assertIn('Docker volumes (never deleted): 2: braise_data, nestle-vn-objects', result.stdout)
        calls = self.docker_log.read_text().splitlines()
        self.assertEqual(calls, ['ps --format {{.Image}}', 'volume ls --format {{.Name}}'], 'reads only: no rm, rmi, prune')

    def test_a_held_session_is_never_ended_and_holds_back_ao_session_cleanup(self):
        state = json.loads((self.root / 'ao.json').read_text())
        state['terminated'] = [{**worker('gone-1'), 'isTerminated': True, 'status': 'terminated', 'activity': 'exited'}]
        (self.root / 'ao.json').write_text(json.dumps(state))
        (self.project / 'ship.json').write_text(
            json.dumps({'capacity': {'holdWorktrees': [{'id': 'done-1', 'reason': 'patch not absorbed'}]}})
        )
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertEqual(self.kills(), ['done-2'])
        self.assertIn('HELD done-1: patch not absorbed', result.stdout)
        self.assertIn(['session', 'cleanup'], self.ao_calls(), 'only a held terminated session stops the cleanup')
        (self.project / 'ship.json').write_text(json.dumps({'capacity': {'holdWorktrees': ['gone-1']}}))
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn('not run: it would reach held terminated worktrees (gone-1)', result.stdout)

    def test_unreadable_ao_touches_nothing(self):
        self.env['AO'] = str(self.tool('broken-ao', '#!/bin/sh\nexit 1\n'))
        self.machine(pressure=1, swap=(9900, 10000), free_gib=1)
        self.run_bin('cleanup', '--apply', ok=2)


class OtherHarness(Fixture):
    """Under a harness that keeps no sessions on this Mac (claude-project, none), the machine scripts list and end none: each says so in
    one line, exits 0, and never calls AO; cleanup still reports at a line."""

    cleanup_fixture = Cleanup.cleanup_fixture
    ao_calls = Cleanup.ao_calls

    def setUp(self):
        super().setUp()
        self.cleanup_fixture()
        self.env['SF_HARNESS'] = 'claude-project'

    def test_cleanup_ends_no_session_at_a_line(self):
        self.machine(pressure=1, swap=(0, 1024), free_gib=20)
        result = self.run_bin('cleanup', '--apply', ok=1)
        self.assertIn('the claude-project harness keeps no sessions on this Mac to end or reclaim; nothing is touched', result.stderr)
        self.assertEqual(self.ao_calls(), [])
        self.assertIn('0, ended', result.stdout)

    def test_prune_worktrees_touches_nothing_and_says_why(self):
        result = self.run_bin('prune-worktrees', '--apply', ok=0)
        self.assertIn('the claude-project harness keeps no sessions on this Mac to prune', result.stdout)
        self.assertEqual(json.loads(self.run_bin('prune-worktrees', '--json', ok=0).stdout), [])
        self.assertEqual(self.ao_calls(), [])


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
