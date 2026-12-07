"""Each worker contained at start and ended whole (ADR 0035 items 1 and 4, sf#796): the dispatcher's side of libexec/contain.

A worker's box is Orca's: every terminal it opens in its workspace runs in its own systemd user scope on Linux and its own session and
process group on the Mac, and every process in it carries the workspace in ORCA_WORKTREE_ID. At start the machine's worker scopes get
their 4 GB cap (Linux); housekeeping caps them again every 10 minutes, so a terminal a worker opens later is capped too. When the
dispatcher ends a worker (workers.stop), everything in its workspace's boxes ends at once, the servers and daemons it detached included.
The script runs on the worker's machine: here, or over ssh from the software-factory checkout there (REMOTE_SF), like wt-cap. Nothing
here fails a tick: a machine that cannot be reached is a line on stderr."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE_SF = '~/Workspace/software-factory'
TIMEOUT = 120


def command(machine: str, args: list) -> list:
    if machine == 'local':
        return [os.environ.get('DISPATCH_CONTAIN') or str(ROOT / 'libexec' / 'contain'), *args]
    sf = os.environ.get('DISPATCH_REMOTE_SF', REMOTE_SF)     # the remote shell expands ~
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', machine, f'{sf}/libexec/contain ' + ' '.join(shlex.quote(a) for a in args)]


def _run(machine: str, args: list) -> str:
    """'' when it ran, else what went wrong (said on stderr too)."""
    try:
        done = subprocess.run(command(machine, args), capture_output=True, text=True, check=False, timeout=TIMEOUT, stdin=subprocess.DEVNULL)
        why = '' if done.returncode == 0 else ((done.stderr or done.stdout).strip()[:300] or f'exit {done.returncode}')
    except (OSError, subprocess.TimeoutExpired) as err:
        why = str(err)[:300]
    if why:
        print(f'dispatch: contain {args[0]} on {machine}: {why}', file=sys.stderr, flush=True)
    return why


def cap(machine: str, workspace: str | None = None, under=()) -> str:
    """The 4 GB cap on the scopes of one worker's workspace, or of every worker in the repo checkouts `under` (housekeeping)."""
    return _run(machine, ['cap', *(['--workspace', workspace] if workspace else []), *[a for u in under for a in ('--under', u)], '--json'])


def end(machine: str, workspace: str) -> str:
    """Everything in the worker's workspace ends at once."""
    return _run(machine, ['end', '--workspace', workspace, '--json'])


def run(config, skip=()) -> None:
    """Housekeeping: cap again the worker scopes in the repos the dispatcher tracks on each machine (their wt_cap checkouts)."""
    for name, machine in config.machines.items():
        if name not in skip and machine.wt_cap:
            cap(name, under=machine.wt_cap)
