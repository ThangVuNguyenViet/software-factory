"""ADR 0035 items 1 and 4 (sf#796): every worker is contained at start and everything under it ends at once when it ends.

brother-vm dropped off the network on 7 Dec 2026 with its swap full of what workers had left behind: grill-with-ui servers started with
`serve --detach`, dev servers and build daemons that had left the worker's process group, so stopping the worker's terminal never
reached them (the common cause of dev-tool leaks: killing one tracked process instead of the whole group). Orca runs every terminal of a
worker with ORCA_WORKTREE_ID set to its workspace, and on Linux in its own systemd user scope (orca_pty_*.scope); every process the
worker starts inherits both. These tests start real processes (and, where a systemd user manager answers, real scopes) and drive
libexec/contain the way the dispatcher does."""
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONTAIN = ROOT / 'libexec' / 'contain'

WORKER = ('import os, subprocess, sys, time\n'
          'p = subprocess.Popen(["sleep", "120"], start_new_session=True)\n'      # a server that leaves the worker's process group
          'open(sys.argv[1], "w").write(str(p.pid))\n'
          'time.sleep(120)\n')


def alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    stat = subprocess.run(['ps', '-o', 'stat=', '-p', str(pid)], capture_output=True, text=True).stdout.strip()
    return bool(stat) and not stat.startswith('Z')


def gone_within(pid: int, seconds: float = 10.0) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if not alive(pid):
            return True
        time.sleep(0.1)
    return False


def systemd_user() -> bool:
    if sys.platform != 'linux' or not shutil.which('systemd-run'):
        return False
    return subprocess.run(['systemctl', '--user', 'is-system-running'], capture_output=True, text=True).stdout.strip() in ('running', 'degraded')


class Box(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.pids, self.units = [], []
        self.addCleanup(self.cleanup)

    def cleanup(self):
        for unit in self.units:
            subprocess.run(['systemctl', '--user', 'stop', unit], capture_output=True)
        for pid in self.pids:
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    def worktree(self, name: str, linked: bool = True) -> str:
        """A workspace id as Orca writes it, '<repo id>::<path>'. A linked worktree has a .git file; a main checkout a .git folder."""
        path = self.root / name
        path.mkdir()
        if linked:
            (path / '.git').write_text(f'gitdir: {self.root}/main/.git/worktrees/{name}\n')
        else:
            (path / '.git').mkdir()
        return f'repo-{uuid.uuid4().hex[:8]}::{path}'

    def worker(self, workspace: str, scope: str = None) -> tuple:
        """A worker's terminal in its own session, as Orca starts it, and the server it detached. (pid, server pid)."""
        note = self.root / f'server-{uuid.uuid4().hex[:6]}'
        cmd = [sys.executable, '-c', WORKER, str(note)]
        if scope:
            self.units.append(scope + '.scope')
            cmd = ['systemd-run', '--user', '--scope', '--quiet', '--unit', scope, *cmd]
        p = subprocess.Popen(cmd, env={**os.environ, 'ORCA_WORKTREE_ID': workspace}, start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.pids.append(p.pid)
        end = time.time() + 10
        while not note.exists() and time.time() < end:
            time.sleep(0.05)
        server = int(note.read_text())
        self.pids.append(server)
        return p.pid, server

    def contain(self, *args, env=None) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(CONTAIN), *args, '--json'], capture_output=True, text=True, timeout=60,
                              env={**os.environ, **(env or {})})

    def rows(self, done) -> list:
        return [json.loads(l) for l in done.stdout.splitlines() if l.startswith('{')]


class End(Box):
    def test_ending_a_worker_ends_the_server_it_detached_and_leaves_other_workers(self):
        mine, theirs = self.worktree('sf-796-build'), self.worktree('sf-797-build')
        worker, server = self.worker(mine)
        other, other_server = self.worker(theirs)
        done = self.contain('end', '--workspace', mine)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(gone_within(worker), 'the worker still runs')
        self.assertTrue(gone_within(server), 'the server it detached still runs')
        self.assertTrue(alive(other) and alive(other_server), "another worker's processes were ended")

    def test_a_workspace_given_as_its_path_is_the_same_workspace(self):
        mine = self.worktree('sf-796-build')
        worker, server = self.worker(mine)
        done = self.contain('end', '--workspace', mine.split('::', 1)[1])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(gone_within(worker) and gone_within(server))

    def test_a_main_checkout_is_never_ended(self):
        main = self.worktree('software-factory', linked=False)       # where the owner works and the dispatcher's loop runs
        worker, server = self.worker(main)
        done = self.contain('end', '--workspace', main)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn('main checkout', done.stderr)
        time.sleep(0.5)
        self.assertTrue(alive(worker) and alive(server))

    def test_it_never_ends_itself_or_the_shell_that_runs_it(self):
        mine = self.worktree('sf-796-build')
        worker, server = self.worker(mine)
        shell = subprocess.run(['bash', '-c', f'{sys.executable} {CONTAIN} end --workspace "$ORCA_WORKTREE_ID" --grace 1 >/dev/null; echo alive'],
                               env={**os.environ, 'ORCA_WORKTREE_ID': mine}, capture_output=True, text=True, timeout=60, start_new_session=True)
        self.assertEqual(shell.stdout.strip(), 'alive', shell.stderr)
        self.assertTrue(gone_within(worker) and gone_within(server))

    def test_a_dry_run_ends_nothing_and_names_what_it_would_end(self):
        mine = self.worktree('sf-796-build')
        worker, server = self.worker(mine)
        done = self.contain('end', '--workspace', mine, '--dry-run')
        self.assertEqual(done.returncode, 0, done.stderr)
        named = {p for r in self.rows(done) for p in r.get('pids', [])}
        self.assertLessEqual({worker, server}, named)
        time.sleep(0.5)
        self.assertTrue(alive(worker) and alive(server))


@unittest.skipUnless(systemd_user(), 'needs a systemd user manager (Linux)')
class Scope(Box):
    """Orca's own scope per terminal (orca_pty_*.scope) is the worker's box on Linux; these use real transient scopes of that name."""

    def scope(self) -> str:
        return f'orca_pty_sftest_{uuid.uuid4().hex[:10]}'

    def show(self, unit: str, prop: str) -> str:
        return subprocess.run(['systemctl', '--user', 'show', unit, '-p', prop, '--value'], capture_output=True, text=True).stdout.strip()

    def test_cap_puts_a_4_gb_memory_cap_on_the_workers_scope(self):
        mine, unit = self.worktree('sf-796-build'), self.scope()
        self.worker(mine, scope=unit)
        done = self.contain('cap', '--workspace', mine)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.show(unit + '.scope', 'MemoryMax'), str(4 * 1024 ** 3))

    def test_cap_without_a_workspace_caps_every_worker_and_never_a_main_checkout(self):
        worker_unit, main_unit = self.scope(), self.scope()
        self.worker(self.worktree('sf-796-build'), scope=worker_unit)
        self.worker(self.worktree('software-factory', linked=False), scope=main_unit)
        done = self.contain('cap')
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.show(worker_unit + '.scope', 'MemoryMax'), str(4 * 1024 ** 3))
        self.assertEqual(self.show(main_unit + '.scope', 'MemoryMax'), 'infinity')

    def test_ending_stops_the_scope_so_a_process_that_dropped_the_workspace_goes_too(self):
        mine, unit = self.worktree('sf-796-build'), self.scope()
        worker, server = self.worker(mine, scope=unit)
        # a process in the worker's scope with none of its environment (env -i), as a daemon that scrubs it would be
        hidden = subprocess.Popen(['bash', '-c', f'echo $$ > {self.root}/hidden; exec env -i sleep 120'], start_new_session=True,
                                  env={**os.environ, 'ORCA_WORKTREE_ID': mine})
        self.pids.append(hidden.pid)
        cgroup = Path(f'/proc/{worker}/cgroup').read_text().strip().split('::', 1)[1]
        Path(f'/sys/fs/cgroup{cgroup}/cgroup.procs').write_text(str(hidden.pid))     # moved into the worker's scope
        time.sleep(0.3)
        done = self.contain('end', '--workspace', mine)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(unit + '.scope', [r.get('unit') for r in self.rows(done)])
        self.assertTrue(gone_within(worker) and gone_within(server) and gone_within(hidden.pid))
        self.assertEqual(self.show(unit + '.scope', 'ActiveState'), 'inactive')


if __name__ == '__main__':
    unittest.main()
