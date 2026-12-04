"""wt-cap on every tick, on both machines (ticket #524): finished workspaces are deleted so the cap is never reached by merged work.
The Mac runs libexec/wt-cap; brother-vm runs it over ssh. wt-cap itself refuses anything unmerged, dirty or unpushed. A machine that
cannot be reached is said on stderr and never fails the tick. Output is kept in <state>/wt-cap.log."""
from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def command(machine: str, repo: str, dry_run: bool) -> list:
    tail = ['--orca'] + (['--dry-run'] if dry_run else [])    # --orca: the Orca session goes with the worktree, right after the merge
    if machine == 'local':
        return [os.environ.get('DISPATCH_WT_CAP') or str(ROOT / 'libexec' / 'wt-cap'), '--repo', os.path.expanduser(repo), *tail]
    return ['ssh', machine, f'{repo}/libexec/wt-cap --repo {repo}' + ''.join(f' {t}' for t in tail)]    # the remote shell expands ~


def run(config, state: Path, dry_run: bool = False) -> None:
    state.mkdir(parents=True, exist_ok=True)
    with (state / 'wt-cap.log').open('a') as log:
        for name, machine in config.machines.items():
            for repo in machine.wt_cap:
                cmd = command(name, repo, dry_run)
                try:
                    done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
                    code, text = done.returncode, (done.stdout + done.stderr).strip()
                except (OSError, subprocess.TimeoutExpired) as err:
                    code, text = 1, str(err)
                log.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {name} {repo} exit={code}\n' + ''.join(f'  {l}\n' for l in text.splitlines()))
                if code:
                    print(f'dispatch: wt-cap {name} {repo}: {text[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)
