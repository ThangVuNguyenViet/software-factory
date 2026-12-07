"""libexec/proc-reap (sf#790): brother-vm ran out of memory on 7 Dec with 96 grill-with-ui servers (83 of them over a day old and
serving no page the owner waits on) and settled pi workers still open. The reaper ends, on the machine it runs on:
  - grill-with-ui `serve` and `wait` processes of a session that finished or whose folder is gone, and, given the holds, those older
    than --max-age-hours whose session is not held (the waiting pages, the open tasks' grill sessions, an open task's review session);
  - settled Orca workers (succeeded, failed, stopped) that still hold a terminal, unless they belong to an open task or a held dispatch.
Real processes are started and checked for being killed; Orca is a fake `orca` on PATH that records the calls. HOME is the test's
folder: the reaper only touches sessions under ~/.grill-with-ui/sessions and ~/.orca/bots/god/review-sessions, so the machine's own
servers are never in reach of a test."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
REAP = ROOT / 'libexec' / 'proc-reap'

FAKE_ORCA = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ['ORCA_CALLS'], 'a') as f:
    f.write(json.dumps(a) + '\n')
pages = json.load(open(os.environ['ORCA_PAGES']))
if a[:2] == ['orchestration', 'worker-list']:
    cursor = a[a.index('--cursor') + 1] if '--cursor' in a else None
    page = int(cursor) if cursor else 0
    nxt = str(page + 1) if page + 1 < len(pages) else None
    print(json.dumps({'ok': True, 'result': {'workers': pages[page], 'nextCursor': nxt}}))
elif a[:2] == ['orchestration', 'worker-release']:
    print(json.dumps({'ok': True, 'result': {'dispatchId': a[a.index('--dispatch') + 1], 'state': 'released'}}))
else:
    sys.exit(1)
'''


FAKE_DOCKER = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
with open(os.environ['DOCKER_CALLS'], 'a') as f:
    f.write(json.dumps(a) + '\n')
rows = json.load(open(os.environ['DOCKER_STATE']))
if a[:1] == ['ps']:
    print('\n'.join(r['Id'] for r in rows))
elif a[:1] == ['inspect']:
    print(json.dumps([r for r in rows if r['Id'] in a[1:]]))
elif a[:1] == ['rm']:
    print(a[-1])
else:
    sys.exit(1)
'''


FAKE_DEVICES = r'''#!/usr/bin/env python3
import json, os, sys
tool, a = os.path.basename(sys.argv[0]), sys.argv[1:]
with open(os.environ['DEVICE_CALLS'], 'a') as f:
    f.write(json.dumps([tool, *a]) + '\n')
booted = json.load(open(os.environ['DEVICE_STATE']))
if tool == 'adb' and a == ['devices']:
    print('List of devices attached')
    for d in booted['android']:
        print(d['serial'] + '\tdevice')
elif tool == 'adb' and a[:1] == ['-s'] and a[2:] == ['emu', 'avd', 'name']:
    print(next(d['avd'] for d in booted['android'] if d['serial'] == a[1]) + '\nOK')
elif tool == 'adb' and a[2:] == ['emu', 'kill']:
    print('OK: killing emulator, bye bye')
elif tool == 'xcrun' and a[:4] == ['simctl', 'list', 'devices', 'booted']:
    print(json.dumps({'devices': {'com.apple.CoreSimulator.SimRuntime.iOS-18-2': [
        {'udid': d['udid'], 'name': d['name'], 'state': 'Booted'} for d in booted['ios']]}}))
elif tool == 'xcrun' and a[:2] == ['simctl', 'shutdown']:
    pass
else:
    sys.exit(1)
'''


def worker(dispatch, state, workspace, liveness='live', terminal_state='retained'):
    return {'dispatchId': dispatch, 'state': state, 'liveness': liveness, 'terminalState': terminal_state,
            'workspace': workspace, 'agent': 'pi'}


class ReapCase(unittest.TestCase):
    """A fake `orca` on PATH, HOME the test's folder, real processes started and stopped."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        (self.bin / 'orca').write_text(FAKE_ORCA)
        (self.bin / 'orca').chmod(0o755)
        self.calls = self.tmp / 'orca-calls'
        self.calls.touch()
        self.pages = self.tmp / 'pages.json'
        self.pages.write_text(json.dumps([[]]))
        self.server = self.tmp / 'skills' / 'grill-with-ui' / 'server.mjs'
        self.procs = []
        self.addCleanup(self.stop_all)

    def stop_all(self):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait()

    def session(self, name, finished=False, root=None):
        d = (root or self.tmp / '.grill-with-ui' / 'sessions' / 'home-u-Workspace-carehub') / name
        d.mkdir(parents=True)
        (d / 'state.json').write_text(json.dumps({'topic': name, **({'finished': {'at': '2026-12-06T10:00:00Z'}} if finished else {})}))
        return d

    def start(self, mode, session):
        """A process whose command line is a grill-with-ui server's: `<python> -c <sleep> <skills>/grill-with-ui/server.mjs serve --session DIR`."""
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', str(self.server), mode, '--session', str(session)])
        self.procs.append(p)
        return p

    def reap(self, *args, holds=None):
        env = {**os.environ, 'HOME': str(self.tmp), 'PATH': f'{self.bin}:{os.environ["PATH"]}', 'ORCA_CALLS': str(self.calls), 'ORCA_PAGES': str(self.pages)}
        argv = [sys.executable, str(REAP), '--json', *args]
        if holds is not None:
            argv += ['--holds', '-']
        done = subprocess.run(argv, input=json.dumps(holds) if isinstance(holds, dict) else holds, capture_output=True, text=True,
                              env=env, timeout=60)
        time.sleep(0.3)
        return done

    def gone(self, p):
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            return False
        return True

    def released(self):
        return [c[c.index('--dispatch') + 1] for c in map(json.loads, self.calls.read_text().splitlines()) if c[:2] == ['orchestration', 'worker-release']]

    def in_worktree(self, repo, folder, *argv):
        """A real process whose working folder is ~/Workspace/<repo>/worktrees/<folder> (HOME is the test's folder)."""
        where = self.tmp / 'Workspace' / repo / 'worktrees' / folder
        where.mkdir(parents=True, exist_ok=True)
        p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', *argv], cwd=where)
        self.procs.append(p)
        return p


class Reap(ReapCase):
    # ---- grill-with-ui servers ----

    def test_a_finished_sessions_serve_and_wait_end_and_a_young_open_session_stays(self):
        done_s, open_s = self.session('20261205-065149', finished=True), self.session('20261207-035858')
        serve, wait, live = self.start('serve', done_s), self.start('wait', done_s), self.start('serve', open_s)
        out = self.reap(holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.gone(serve) and self.gone(wait), out.stdout)
        self.assertIsNone(live.poll())
        self.assertIn('session finished', out.stdout)

    def test_a_session_whose_folder_is_gone_ends(self):
        s = self.session('20261205-083507')
        p = self.start('serve', s)
        (s / 'state.json').unlink()
        s.rmdir()
        self.reap(holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertTrue(self.gone(p))

    def test_over_the_age_limit_and_not_held_ends_but_a_held_session_stays(self):
        stale, waiting = self.session('20261206-041851'), self.session('20261206-193150')
        old, kept = self.start('serve', stale), self.start('serve', waiting)
        old_wait = self.start('wait', stale)
        out = self.reap('--max-age-hours', '0', holds={'tasks': [], 'sessions': [str(waiting)], 'dispatches': []})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.gone(old) and self.gone(old_wait), out.stdout)
        self.assertIsNone(kept.poll(), out.stdout)

    def test_under_the_age_limit_stays(self):
        p = self.start('serve', self.session('20261207-034923'))
        self.reap('--max-age-hours', '24', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertIsNone(p.poll())

    def test_a_review_session_of_an_open_task_stays_and_of_a_closed_one_ends(self):
        reviews = self.tmp / '.orca' / 'bots' / 'god' / 'review-sessions'
        mine = self.session('ThangVuNguyenViet__software-factory-662-3becbbb6', root=reviews)
        other = self.session('ThangVuNguyenViet__software-factory-66-0751ce4', root=reviews)
        kept, ended = self.start('serve', mine), self.start('serve', other)
        self.reap('--max-age-hours', '0', holds={'tasks': ['ThangVuNguyenViet/software-factory#662'], 'sessions': [], 'dispatches': []})
        self.assertIsNone(kept.poll())
        self.assertTrue(self.gone(ended))

    def test_a_session_outside_the_session_folders_is_never_touched(self):
        p = self.start('serve', self.session('e', finished=True, root=self.tmp / 'elsewhere'))
        self.reap('--max-age-hours', '0', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertIsNone(p.poll())

    def test_without_holds_only_finished_sessions_end(self):
        fin, stale = self.session('a', finished=True), self.session('b')
        f, s = self.start('serve', fin), self.start('serve', stale)
        out = self.reap('--max-age-hours', '0')
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(self.gone(f))
        self.assertIsNone(s.poll(), out.stdout)

    def test_dry_run_ends_nothing_and_says_what_it_would_end(self):
        p = self.start('serve', self.session('c', finished=True))
        out = self.reap('--dry-run', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertIsNone(p.poll())
        rows = [json.loads(l) for l in out.stdout.splitlines()]
        self.assertEqual([(r['kind'], r['pid'], r['did']) for r in rows], [('grill', p.pid, 'would end')])

    def test_holds_that_cannot_be_read_end_nothing(self):
        p = self.start('serve', self.session('d', finished=True))
        out = self.reap(holds='{not json')
        self.assertEqual(out.returncode, 2)
        self.assertIsNone(p.poll())
        self.assertEqual(self.released(), [])

    # ---- settled Orca workers ----

    def test_settled_workers_of_closed_tasks_are_released_and_the_rest_stay(self):
        wt = '857b::/home/u/Workspace/software-factory/worktrees/software-factory/'
        self.pages.write_text(json.dumps([
            [worker('ctx_closed00001', 'succeeded', wt + 'software-factory-697-build'),
             worker('ctx_critic00001', 'succeeded', wt + 'critic-666-0751ce4', liveness='unverifiable'),
             worker('ctx_running0001', 'ready', wt + 'software-factory-700-build'),
             worker('ctx_opentask001', 'succeeded', wt + 'software-factory-790-build'),
             worker('ctx_opencritic1', 'failed', wt + 'critic-790-1d01902')],
            [worker('ctx_heldsess001', 'succeeded', wt + 'software-factory-800-grill'),
             worker('ctx_released001', 'succeeded', wt + 'software-factory-650-build', terminal_state='released'),
             worker('ctx_exited00001', 'stopped', wt + 'software-factory-642-grill', liveness='exited'),
             worker('ctx_folder00001', 'succeeded', 'folder:015bac1d-df1b-44e9-9c82-979fdabe88fc'),
             worker('ctx_stopped0001', 'stopped', wt + 'software-factory-634-grill')],
        ]))
        out = self.reap(holds={'tasks': ['ThangVuNguyenViet/software-factory#790'], 'sessions': [], 'dispatches': ['ctx_heldsess001']})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(sorted(self.released()), ['ctx_closed00001', 'ctx_critic00001', 'ctx_stopped0001'], out.stdout)

    def test_without_holds_no_worker_is_released(self):
        self.pages.write_text(json.dumps([[worker('ctx_closed00001', 'succeeded', 'x::/w/software-factory-697-build')]]))
        self.reap()
        self.assertEqual(self.released(), [])

    def test_dry_run_releases_nothing(self):
        self.pages.write_text(json.dumps([[worker('ctx_closed00001', 'succeeded', 'x::/w/software-factory-697-build')]]))
        out = self.reap('--dry-run', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertEqual(self.released(), [])
        self.assertIn('"ctx_closed00001"', out.stdout)


    def test_a_session_folder_without_state_json_counts_as_gone(self):
        s = self.session('20261205-112651')
        (s / 'state.json').unlink()
        p = self.start('serve', s)
        out = self.reap(holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertTrue(self.gone(p), out.stdout)
        self.assertIn('session gone', out.stdout)

    def test_a_worker_in_a_repo_the_dispatcher_does_not_track_stays(self):
        home = '857b::' + str(self.tmp / 'Workspace')
        self.pages.write_text(json.dumps([[worker('ctx_belluni0001', 'succeeded', home + '/belluni/worktrees/belluni-12-grill'),
                                            worker('ctx_closed00001', 'succeeded', home + '/carehub/worktrees/carehub-1157-build')]]))
        self.reap(holds={'tasks': [], 'sessions': [], 'dispatches': [], 'repos': ['carehub', 'software-factory']})
        self.assertEqual(self.released(), ['ctx_closed00001'])

    # ---- what else runs in a worktree (ADR 0035 item 2: a process belongs to the task whose worktree it runs in) ----

    @unittest.skipUnless(sys.platform.startswith('linux') or sys.platform == 'darwin', 'reads each process\'s working folder')
    def test_a_process_left_in_a_closed_tasks_worktree_ends_and_an_open_tasks_stays(self):
        left = self.in_worktree('carehub', 'carehub-1157-build', 'flutter_tester')
        mine = self.in_worktree('carehub', 'carehub-1231-build', 'flutter_tester')
        live = self.in_worktree('carehub', 'carehub-1188-build', 'dart')
        allowed = self.in_worktree('carehub', 'carehub-1159-prototype', 'cloudflared')
        home = '857b::' + str(self.tmp / 'Workspace')
        self.pages.write_text(json.dumps([[worker('ctx_running0001', 'ready', home + '/carehub/worktrees/carehub-1188-build')]]))
        out = self.reap('--worktree-grace-hours', '0', holds={'tasks': ['Braise-Lab/carehub#1231'], 'sessions': [], 'dispatches': [],
                                                               'allow': ['cloudflared']})
        self.assertEqual(out.returncode, 0, out.stderr)
        rows = [json.loads(l) for l in out.stdout.splitlines()]
        self.assertEqual([r['pid'] for r in rows if r['kind'] == 'worktree'], [left.pid], out.stdout)
        self.assertTrue(self.gone(left))
        for p in (mine, live, allowed):
            self.assertIsNone(p.poll())

    def test_a_worktree_process_younger_than_the_grace_stays(self):
        p = self.in_worktree('carehub', 'carehub-1157-build', 'flutter_tester')
        out = self.reap('--worktree-grace-hours', '1', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertNotIn('"worktree"', out.stdout)
        self.assertIsNone(p.poll())

    def test_without_holds_no_worktree_process_ends(self):
        p = self.in_worktree('carehub', 'carehub-1157-build', 'flutter_tester')
        out = self.reap('--worktree-grace-hours', '0')
        self.assertNotIn('"worktree"', out.stdout)
        self.assertIsNone(p.poll())


class Containers(ReapCase):
    """ADR 0035 item 10: every Docker container a worker starts carries its task (sf.task) and worktree (sf.worktree) as labels, and
    `docker compose` labels its working folder itself. The sweep removes a container whose task is done, by the same rule as a process
    left in a worktree: no open task, no live worker there, a repo the dispatcher tracks, older than the grace. A container with no
    worktree of ours (the machine's own Postgres) is never touched. Docker is a fake `docker` on PATH that records the calls."""

    def setUp(self):
        super().setUp()
        (self.bin / 'docker').write_text(FAKE_DOCKER)
        (self.bin / 'docker').chmod(0o755)
        self.docker_calls = self.tmp / 'docker-calls'
        self.docker_calls.touch()
        self.docker_state = self.tmp / 'docker.json'
        self.docker_state.write_text('[]')
        self.ws = self.tmp / 'Workspace'
        patcher = mock.patch.dict(os.environ, {'DOCKER_CALLS': str(self.docker_calls), 'DOCKER_STATE': str(self.docker_state)})
        patcher.start()
        self.addCleanup(patcher.stop)

    def container(self, cid, created='2026-12-06T01:00:00.123456789Z', image='postgres:16', **labels):
        return {'Id': cid, 'Name': '/' + cid, 'Created': created, 'Config': {'Image': image, 'Labels': labels or None}}

    def tagged(self, cid, task, folder, repo='carehub', **kw):
        return self.container(cid, **{'sf.task': task, 'sf.worktree': str(self.ws / repo / 'worktrees' / folder)}, **kw)

    def compose(self, cid, where, **kw):
        return self.container(cid, **{'com.docker.compose.project.working_dir': str(where)}, **kw)

    def removed(self):
        return [c[-1] for c in map(json.loads, self.docker_calls.read_text().splitlines()) if c[:1] == ['rm']]

    def test_containers_of_done_tasks_go_and_the_rest_stay(self):
        wt = self.ws / 'carehub' / 'worktrees'
        self.docker_state.write_text(json.dumps([
            self.tagged('c1done', 'Braise-Lab/carehub#1157', 'carehub-1157-build'),
            self.tagged('c2open', 'Braise-Lab/carehub#1231', 'carehub-1231-build'),
            self.compose('c3compose', wt / 'carehub-1160-build' / 'backend'),
            self.compose('c4live', wt / 'carehub-1188-build'),
            self.container('c5mine'),
            self.tagged('c6other', 'Someone/belluni#12', 'belluni-12-grill', repo='belluni'),
            self.compose('c7elsewhere', self.tmp / 'projects' / 'x'),
        ]))
        home = '857b::' + str(self.ws)
        self.pages.write_text(json.dumps([[worker('ctx_running0001', 'ready', home + '/carehub/worktrees/carehub-1188-build')]]))
        out = self.reap('--worktree-grace-hours', '1', holds={'tasks': ['Braise-Lab/carehub#1231'], 'sessions': [], 'dispatches': [],
                                                              'repos': ['carehub', 'software-factory']})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(sorted(self.removed()), ['c1done', 'c3compose'], out.stdout)
        rows = [json.loads(l) for l in out.stdout.splitlines() if '"container"' in l]
        self.assertEqual(sorted((r['id'], r['did']) for r in rows), [('c1done', 'removed'), ('c3compose', 'removed')])

    def test_a_container_younger_than_the_grace_stays(self):
        now = time.strftime('%Y-%m-%dT%H:%M:%S.000000000Z', time.gmtime())
        self.docker_state.write_text(json.dumps([self.tagged('c1done', 'Braise-Lab/carehub#1157', 'carehub-1157-build', created=now)]))
        self.reap('--worktree-grace-hours', '1', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertEqual(self.removed(), [])

    def test_dry_run_and_no_holds_remove_nothing(self):
        self.docker_state.write_text(json.dumps([self.tagged('c1done', 'Braise-Lab/carehub#1157', 'carehub-1157-build')]))
        out = self.reap('--dry-run', holds={'tasks': [], 'sessions': [], 'dispatches': []})
        self.assertEqual(self.removed(), [])
        self.assertIn('"would remove"', out.stdout)
        self.reap()
        self.assertEqual(self.removed(), [])


class Devices(ReapCase):
    """ADR 0035 item 10: a booted iOS simulator or Android emulator that no live worker uses is shut down. A device is used when a process
    in a held worktree (a live worker's, an open task's, another repo's) names it (its serial, AVD name, UDID or name), and every device is
    used while such a process runs a device tool (flutter run, fdb, adb, simctl, xcodebuild ...) naming none. Its age is its emulator's
    (qemu) or simulator's (launchd_sim) process's; one younger than the grace stays. `adb` and `xcrun` are fakes that record the calls."""

    UDID1, UDID2 = '6F1A2B3C-0000-4000-8000-000000000001', '6F1A2B3C-0000-4000-8000-000000000002'

    def setUp(self):
        super().setUp()
        for tool in ('adb', 'xcrun'):
            (self.bin / tool).write_text(FAKE_DEVICES)
            (self.bin / tool).chmod(0o755)
        self.device_calls, self.device_state = self.tmp / 'device-calls', self.tmp / 'devices.json'
        self.device_calls.touch()
        self.device_state.write_text(json.dumps({
            'android': [{'serial': 'emulator-5554', 'avd': 'Pixel_7'}, {'serial': 'emulator-5556', 'avd': 'Pixel_Tablet'}],
            'ios': [{'udid': self.UDID1, 'name': 'iPhone 16 Pro'}, {'udid': self.UDID2, 'name': 'iPad Air 11-inch (M2)'}]}))
        patcher = mock.patch.dict(os.environ, {'DEVICE_CALLS': str(self.device_calls), 'DEVICE_STATE': str(self.device_state)})
        patcher.start()
        self.addCleanup(patcher.stop)
        sdk = '/home/u/Android/Sdk/emulator/qemu/linux-x86_64/qemu-system-x86_64'
        sim = '/Library/Developer/PrivateFrameworks/CoreSimulator.framework/Resources/bin/launchd_sim'
        for argv in ([sdk, '-avd', 'Pixel_7', '-port', '5554'], [sdk, '-avd', 'Pixel_Tablet', '-port', '5556'],
                     [sim, f'/Users/u/Library/Developer/CoreSimulator/Devices/{self.UDID1}/data/var/run/launchd_bootstrap.plist'],
                     [sim, f'/Users/u/Library/Developer/CoreSimulator/Devices/{self.UDID2}/data/var/run/launchd_bootstrap.plist']):
            self.procs.append(subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)', *argv], cwd=self.tmp))
        home = '857b::' + str(self.tmp / 'Workspace')
        self.pages.write_text(json.dumps([[worker('ctx_running0001', 'ready', home + '/carehub/worktrees/carehub-1188-build')]]))
        self.holds = {'tasks': ['Braise-Lab/carehub#1231'], 'sessions': [], 'dispatches': [], 'repos': ['carehub']}

    def shut(self):
        out = []
        for c in map(json.loads, self.device_calls.read_text().splitlines()):
            if c[0] == 'adb' and c[3:] == ['emu', 'kill']:
                out.append(c[2])
            elif c[:3] == ['xcrun', 'simctl', 'shutdown']:
                out.append(c[3])
        return sorted(out)

    def test_devices_no_held_worktree_names_are_shut_down_and_the_named_ones_stay(self):
        self.in_worktree('carehub', 'carehub-1188-build', 'dart', 'flutter_tools.snapshot', 'run', '-d', 'emulator-5554')
        self.in_worktree('carehub', 'carehub-1231-build', 'fdb', 'launch', '--device', self.UDID1)
        self.in_worktree('carehub', 'carehub-1157-build', 'fdb', 'launch', '--device', 'emulator-5556')    # a closed task's: holds nothing
        out = self.reap('--worktree-grace-hours', '0', holds=self.holds)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(self.shut(), sorted(['emulator-5556', self.UDID2]), out.stdout)
        rows = [json.loads(l) for l in out.stdout.splitlines() if '"device"' in l]
        self.assertEqual(sorted((r['platform'], r['did']) for r in rows), [('android', 'shut down'), ('ios', 'shut down')])

    def test_a_device_tool_naming_no_device_keeps_every_device(self):
        self.in_worktree('carehub', 'carehub-1188-build', 'xcodebuild', 'test', '-scheme', 'Runner')
        out = self.reap('--worktree-grace-hours', '0', holds=self.holds)
        self.assertEqual(self.shut(), [], out.stdout)

    def test_young_devices_dry_run_and_no_holds_shut_nothing(self):
        self.reap('--worktree-grace-hours', '1', holds=self.holds)
        self.assertEqual(self.shut(), [])
        out = self.reap('--worktree-grace-hours', '0', '--dry-run', holds=self.holds)
        self.assertEqual(self.shut(), [])
        self.assertIn('"would shut down"', out.stdout)
        self.reap('--worktree-grace-hours', '0')
        self.assertEqual(self.shut(), [])


class Housekeeping(unittest.TestCase):
    """dispatcher/reap.py (ADR 0035 item 7): the sweep runs on each machine from its own timer (`dispatch sweep`), so it still works when the
    Mac cannot reach the machine. Each sweep reads the open tasks itself; the Mac's housekeeping also pushes what only it knows (the pages
    that wait on the owner, GOD's deep-dive sessions) to every machine, and a sweep uses that push while it is under an hour old."""

    def setUp(self):
        sys.path.insert(0, str(ROOT))
        from dispatcher import askpage, ledger, reap, steps
        self.askpage, self.ledger, self.reap = askpage, ledger, reap
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.state = self.tmp / 'state'
        self.state.mkdir()
        self.config = steps.load_config(ROOT / 'dispatcher.yaml')
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        self.seen = self.tmp / 'seen'
        self.seen.mkdir()
        # this machine's proc-reap and ssh to each other machine: both keep what they were asked and what came on stdin
        record = ('#!/bin/sh\nn=$(ls "$SEEN" | wc -l | tr -d " ")\nprintf "%s\\n" "$@" > "$SEEN/$n.args"\ncat > "$SEEN/$n.stdin"\n'
                  'echo \'{"kind": "grill", "pid": 1, "did": "ended"}\'\n')
        for name in ('proc-reap', 'ssh'):
            (self.bin / name).write_text(record)
            (self.bin / name).chmod(0o755)
        env = {'PATH': f'{self.bin}:{os.environ["PATH"]}', 'SEEN': str(self.seen), 'DISPATCH_PROC_REAP': str(self.bin / 'proc-reap')}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)

    def task(self, number, workers=(), **artifacts):
        refs = tuple(self.ledger.WorkerRef(d, 'run_x', 'brother-vm', 'build', 'build') for d in workers)
        return self.ledger.Task(id=f'Braise-Lab/carehub#{number}', repo='Braise-Lab/carehub', number=number, title='t', body='',
                                step='build', ui=False, approvals=frozenset(), workers=refs, artifacts=artifacts)

    def calls(self):
        out = []
        for args in sorted(self.seen.glob('*.args'), key=lambda p: int(p.stem)):
            text = args.with_suffix('.stdin').read_text()
            out.append((args.read_text().split('\n')[:-1], json.loads(text) if text.strip() else None))
        return out

    def test_the_holds_are_the_open_tasks_their_sessions_workers_waiting_pages_and_deep_dives(self):
        self.askpage.write_waiting(self.state, [{'key': 'grill:Braise-Lab/carehub#1241', 'task': 'Braise-Lab/carehub#1241', 'title': 't',
                                                 'what': 'w', 'url': 'u', 'session': '/home/u/.grill-with-ui/sessions/c/20261207-035102'}])
        page = self.tmp / 'page-session'
        page.mkdir()
        (page / 'state.json').write_text('{}')
        self.askpage.add_page(self.state, 'page:x', 't', 'w', 'u', str(page))
        (self.state / 'sessions.jsonl').write_text(json.dumps({'id': 's1', 'request': 'why', 'dispatch': 'ctx_deepdive0001'}) + '\n')
        tasks = [self.task(1231, workers=['ctx_primary0001'], **{'grill-session': '/home/u/.grill-with-ui/sessions/c/20261206-193150'})]
        held = self.reap.holds(self.config, self.state, tasks)
        self.assertEqual({k: held[k] for k in ('tasks', 'sessions', 'dispatches')}, {
            'tasks': ['Braise-Lab/carehub#1231', 'Braise-Lab/carehub#1241'],
            'sessions': sorted([str(page), '/home/u/.grill-with-ui/sessions/c/20261206-193150', '/home/u/.grill-with-ui/sessions/c/20261207-035102']),
            'dispatches': ['ctx_deepdive0001', 'ctx_primary0001']})
        self.assertIn('carehub', held.get('repos', []))
        self.assertIn('cloudflared', ' '.join(held.get('allow', [])))      # ADR 0035 item 11: dispatcher.yaml's allow-list rides along

    def test_the_mac_pushes_its_holds_to_every_reachable_machine(self):
        self.askpage.write_waiting(self.state, [{'key': 'merge:Braise-Lab/carehub#1241', 'task': 'Braise-Lab/carehub#1241', 'title': 't',
                                                 'what': 'w', 'url': 'u'}])
        self.reap.push(self.config, self.state, skip={'my-pc'}, tasks=[self.task(1231)])
        remote = [(a, h) for a, h in self.calls() if 'brother-vm' in a]
        self.assertEqual(len(remote), 1, self.calls())
        self.assertIn('reap-holds.json', remote[0][0][-1])
        self.assertEqual(remote[0][1]['tasks'], ['Braise-Lab/carehub#1231', 'Braise-Lab/carehub#1241'])
        self.assertFalse([a for a, _ in self.calls() if 'my-pc' in a])
        self.assertEqual(json.loads((self.state / 'reap-holds.json').read_text())['tasks'], remote[0][1]['tasks'])

    def pushed(self, age_seconds, **holds):
        f = self.state / 'reap-holds.json'
        f.write_text(json.dumps({'tasks': [], 'sessions': [], 'dispatches': [], **holds}))
        t = time.time() - age_seconds
        os.utime(f, (t, t))

    def test_a_sweep_adds_a_fresh_push_to_the_open_tasks_it_reads(self):
        self.pushed(600, tasks=['Braise-Lab/carehub#1241'], sessions=['/home/u/.grill-with-ui/sessions/c/x'])
        rows = self.reap.sweep(self.config, self.state, tasks=[self.task(1231)])
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        (args, holds), = calls
        self.assertEqual(args, ['--holds', '-', '--json'])
        self.assertEqual(holds['tasks'], ['Braise-Lab/carehub#1231', 'Braise-Lab/carehub#1241'])
        self.assertIn('/home/u/.grill-with-ui/sessions/c/x', holds['sessions'])
        self.assertEqual(rows, [{'kind': 'grill', 'pid': 1, 'did': 'ended'}])
        self.assertIn('ended=1', (self.state / 'proc-reap.log').read_text())

    def test_a_sweep_that_cannot_read_the_tasks_uses_a_fresh_push(self):
        self.pushed(600, tasks=['Braise-Lab/carehub#1241'])
        with mock.patch.object(self.ledger, 'load', side_effect=self.ledger.GhError('gh: HTTP 502')), mock.patch.object(sys, 'stderr'):
            self.reap.sweep(self.config, self.state)
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        (args, holds), = calls
        self.assertEqual(holds['tasks'], ['Braise-Lab/carehub#1241'])

    def test_with_no_tasks_and_a_stale_push_only_finished_sessions_end(self):
        self.pushed(7200, tasks=['Braise-Lab/carehub#1241'])
        with mock.patch.object(self.ledger, 'load', side_effect=self.ledger.GhError('gh: HTTP 502')), mock.patch.object(sys, 'stderr'):
            self.reap.sweep(self.config, self.state)
        calls = self.calls()
        self.assertEqual(len(calls), 1, calls)
        (args, holds), = calls
        self.assertNotIn('--holds', args)
        self.assertIsNone(holds)


@unittest.skipUnless(sys.platform.startswith('linux') or sys.platform == 'darwin', 'a systemd or launchd timer')
class Timer(unittest.TestCase):
    """bin/sf-install puts the sweep's timer on each machine (ADR 0035 item 7): a systemd user timer on Linux, a launchd agent on the Mac."""

    def setUp(self):
        sys.path.insert(0, str(ROOT))
        from dispatcher import install
        self.install = install
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin = self.tmp / 'bin'
        self.bin.mkdir()
        self.calls = self.tmp / 'calls'
        for name in ('systemctl', 'launchctl'):
            (self.bin / name).write_text(f'#!/bin/sh\necho {name} "$@" >> "{self.calls}"\n')
            (self.bin / name).chmod(0o755)
        patcher = mock.patch.dict(os.environ, {'HOME': str(self.tmp), 'PATH': f'{self.bin}:{os.environ["PATH"]}'})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_missing_timer_is_drift_and_the_fix_installs_and_starts_it(self):
        items = self.install.sweep_items(ROOT)
        self.assertEqual(len(items), 1, items)
        what, why, fix = items[0]
        self.assertIn('sweep', what)
        fix()
        ran = self.calls.read_text()
        if sys.platform == 'darwin':
            plist = self.tmp / 'Library' / 'LaunchAgents' / 'com.software-factory.sweep.plist'
            self.assertIn('sweep', plist.read_text())
            self.assertIn('launchctl bootstrap', ran)
        else:
            units = self.tmp / '.config' / 'systemd' / 'user'
            self.assertIn(f'{ROOT}/bin/dispatch', (units / 'sf-sweep.service').read_text())
            self.assertIn('sweep', (units / 'sf-sweep.service').read_text())
            self.assertIn('OnUnitActiveSec=10min', (units / 'sf-sweep.timer').read_text())
            self.assertIn('systemctl --user enable --now sf-sweep.timer', ran)
        self.assertEqual(self.install.sweep_items(ROOT), [])


if __name__ == '__main__':
    unittest.main()
