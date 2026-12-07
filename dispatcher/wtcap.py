"""wt-cap on every tick, on both machines (ticket #524): finished workspaces are deleted so the cap is never reached by merged work.
The Mac runs libexec/wt-cap; brother-vm runs it over ssh. wt-cap itself refuses an open task's workspace and anything unmerged, dirty
or unpushed (ADR 0030); the waiting pages and questions hold their tasks' workspaces on every machine (--state on the Mac, --hold
with each task id on the others). A machine that cannot be reached is said on stderr and never fails the tick. Output is kept in
<state>/wt-cap.log."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REMOTE_SF = '~/Workspace/software-factory'


def holds(state: Path) -> list:
    """What waits on the owner and so holds a workspace (ADR 0030): the task ids of the waiting gate pages and the open questions, and
    the session folders of the owner pages a session registered."""
    from . import askpage
    try:
        gate = json.loads(askpage.waiting_file(state).read_text()).get('items', [])
    except (OSError, ValueError, AttributeError):
        gate = []
    tasks = [i['task'] for i in gate if i.get('task')] + [a['task'] for a in askpage.open_asks(state) if a.get('task')]
    return list(dict.fromkeys(tasks + [p['session'] for p in askpage.open_pages(state) if p.get('session')]))


def command(machine: str, repo: str, dry_run: bool, state: Path = None, held=()) -> list:
    tail = ['--orca', '--save-leftovers', '~/.orca/bots/god/leftovers'] + (['--dry-run'] if dry_run else [])    # --orca: the Orca session goes with the worktree, right after the merge
    if machine == 'local':
        return [os.environ.get('DISPATCH_WT_CAP') or str(ROOT / 'libexec' / 'wt-cap'), '--repo', os.path.expanduser(repo), *tail,
                *(['--state', str(state)] if state else [])]
    # wt-cap lives in the software-factory checkout on that machine (REMOTE_SF), not in the repo it cleans; the remote shell expands ~
    sf = os.environ.get('DISPATCH_REMOTE_SF', REMOTE_SF)
    tail += [w for h in held if '#' in h for w in ('--hold', shlex.quote(h))]    # a Mac path means nothing there
    # ssh runs a non-login shell: gh in ~/.local/bin (my-pc) was missing, so every task read 'state unknown' and was kept (9 Dec 2026)
    return ['ssh', machine, f'PATH="$HOME/.local/bin:$PATH" {sf}/libexec/wt-cap --repo {repo}' + ''.join(f' {t}' for t in tail)]


def run(config, state: Path, dry_run: bool = False, skip=()) -> None:
    state.mkdir(parents=True, exist_ok=True)
    held = holds(state)
    with (state / 'wt-cap.log').open('a') as log:
        for name, machine in config.machines.items():
            if name in skip:
                continue
            for repo in machine.wt_cap:
                cmd = command(name, repo, dry_run, state, held)
                try:
                    done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
                    code, text = done.returncode, (done.stdout + done.stderr).strip()
                except (OSError, subprocess.TimeoutExpired) as err:
                    code, text = 1, str(err)
                log.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {name} {repo} exit={code}\n' + ''.join(f'  {l}\n' for l in text.splitlines()))
                if code:
                    print(f'dispatch: wt-cap {name} {repo}: {text[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)


def forget() -> None:
    """A new tick: no machine has been cleaned for a disk hold yet."""


def clean_on_disk_hold(config, state, machine: str, ask) -> tuple:
    """STUB(sf#827): run wt-cap for every repo of `machine`, then ask its capacity check again."""
    return ask()
