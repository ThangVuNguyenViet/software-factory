"""What every `ship gate` still keeps from the machine's old gate queue: a refusal to start on a full disk, and at most one gate per worktree.

The queue itself (tickets, memory-sized slots, backfill) is gone (owner, 2026-11-21, sf#344).

Since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction") bin/ship treats `GateAlreadyRunning` as a warning and runs the gate anyway;
`DiskTooFull` is resource protection and still stops it.

Settings: SHIP_GATE_MIN_FREE_GIB (6).
"""

import fcntl
import json
import os
import shutil
import subprocess
import time
from pathlib import Path


def min_free_gib():
    """The free space a gate needs to start. 13 Nov 2026: a gate failed with ENOSPC in ~/.dsh/state with 4.1 GiB free."""
    return float(os.environ.get('SHIP_GATE_MIN_FREE_GIB', '6'))


class DiskTooFull(Exception):
    pass


def require_free_disk(paths=None):
    """Raises DiskTooFull when the disk under the gate's state or the checkout has less than min_free_gib() free."""
    floor = min_free_gib()
    for where in dict.fromkeys(str(p) for p in (paths or [])):
        try:
            usage = shutil.disk_usage(where)
        except OSError:
            continue
        free = usage.free / 1024**3
        if free < floor:
            raise DiskTooFull(
                f'only {free:.1f} GiB is free on the disk holding {where}; a gate needs {floor:.0f} GiB, so it did not start. '
                'Free space, then run it again.'
            )


def sh(args):
    try:
        return subprocess.run(args, check=False, text=True, capture_output=True, timeout=30).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


class GateAlreadyRunning(Exception):
    """A gate is already running or queued for this worktree; its pid and what it runs are in the message."""


def worktree_root():
    return sh(['git', 'rev-parse', '--show-toplevel']) or os.getcwd()


class worktree_guard:
    """At most one gate per worktree: a second start in the same checkout (an agent that started its run twice, a retry beside a
    queued run) is refused at once instead of queueing a duplicate. A non-blocking flock in the worktree's git directory, so a dead
    gate frees it with no clean-up; the file says who holds it."""

    def __init__(self, command='', name='ship-gate.running'):
        self.command = command
        self.name = name
        self.file = None

    def __enter__(self):
        git_dir = sh(['git', 'rev-parse', '--absolute-git-dir'])
        folder = Path(git_dir) if git_dir else Path(worktree_root()) / '.git'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / self.name
        self.file = path.open('a+')
        try:
            fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.file.seek(0)
            holder = {}
            try:
                holder = json.loads(self.file.read() or '{}')
            except ValueError:
                pass
            self.file.close()
            self.file = None
            started = time.strftime('%H:%M', time.localtime(holder['at'])) if holder.get('at') else 'earlier'
            raise GateAlreadyRunning(
                f'a gate is already running for {worktree_root()} (pid {holder.get("pid", "unknown")}, since {started}: '
                f'{holder.get("command", "")[:120]}); wait for it or stop it, never start a second one'
            ) from None
        self.file.seek(0)
        self.file.truncate()
        self.file.write(json.dumps({'pid': os.getpid(), 'at': time.time(), 'command': self.command, 'worktree': worktree_root()}))
        self.file.flush()
        return self

    def __exit__(self, *_):
        if self.file:
            self.file.seek(0)
            self.file.truncate()
            self.file.close()
            self.file = None
