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


def command(machine: str, repo: str, dry_run: bool, state: Path = None, held=(), disk_hold: bool = False, prune: bool = True) -> list:
    tail = ['--orca', '--save-leftovers', '~/.orca/bots/god/leftovers'] + (['--dry-run'] if dry_run else [])    # --orca: the Orca session goes with the worktree, right after the merge
    # sf#827: the disk step alone (idle worktrees' build output, pnpm store prune), the normal pass having just run; one prune per machine
    tail += ['--disk-hold', '--disk-hold-only'] + ([] if prune else ['--no-prune']) if disk_hold else []
    if machine == 'local':
        return [os.environ.get('DISPATCH_WT_CAP') or str(ROOT / 'libexec' / 'wt-cap'), '--repo', os.path.expanduser(repo), *tail,
                *(['--state', str(state)] if state else [])]
    # wt-cap lives in the software-factory checkout on that machine (REMOTE_SF), not in the repo it cleans; the remote shell expands ~
    sf = os.environ.get('DISPATCH_REMOTE_SF', REMOTE_SF)
    tail += [w for h in held if '#' in h for w in ('--hold', shlex.quote(h))]    # a Mac path means nothing there
    # ssh runs a non-login shell: gh in ~/.local/bin (my-pc) was missing, so every task read 'state unknown' and was kept (9 Dec 2026)
    return ['ssh', machine, f'PATH="$HOME/.local/bin:$PATH" {sf}/libexec/wt-cap --repo {repo}' + ''.join(f' {t}' for t in tail)]


def run_machine(name: str, machine, state: Path, held, log, dry_run: bool = False, disk_hold: bool = False) -> None:
    """wt-cap on every repo of one machine; its output goes to `log`, a failure is one line on stderr."""
    for i, repo in enumerate(machine.wt_cap):
        cmd = command(name, repo, dry_run, state, held, disk_hold, prune=i == 0)
        try:
            done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=180)
            code, text = done.returncode, (done.stdout + done.stderr).strip()
        except (OSError, subprocess.TimeoutExpired) as err:
            code, text = 1, str(err)
        log.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {name} {repo} exit={code}' + (' disk-hold' if disk_hold else '') + '\n'
                  + ''.join(f'  {l}\n' for l in text.splitlines()))
        if code:
            print(f'dispatch: wt-cap {name} {repo}: {text[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)


def run(config, state: Path, dry_run: bool = False, skip=()) -> None:
    state.mkdir(parents=True, exist_ok=True)
    held = holds(state)
    with (state / 'wt-cap.log').open('a') as log:
        for name, machine in config.machines.items():
            if name not in skip:
                run_machine(name, machine, state, held, log, dry_run)


DISK_HOLD_EVERY = 600    # owner, #827 ask 34a0e50f42: "Wait 10 minutes between cleanups" while the disk stays full
_cleaned: dict = {}      # machine -> the gate's answer after this tick's disk-hold cleanup


def forget() -> None:
    """A new tick: no machine has been cleaned for a disk hold yet (bin/dispatch tick calls it with reach.forget)."""
    _cleaned.clear()


def disk_held(allowed: bool, line: str) -> bool:
    """The spawn gate held this machine for its disk (`HOLD target=... disk_free=3GB (min 6GB)`), not for RAM or CPU."""
    return not allowed and 'disk_free=' in line


def clean_on_disk_hold(config, state, machine: str, ask, held_line: str, dry_run: bool = False) -> tuple:
    """ADR 0038, sf#827 (owner, grill #665 Q3 A): the machine's gate held for disk. Run wt-cap on every repo of it at once and ask the
    gate again (`ask` returns (allowed, line)); if it still holds for disk, run wt-cap --disk-hold-only (build output of idle worktrees,
    then pnpm store prune with the first repo only) and ask once more. Once per machine per tick: a later read in the same tick keeps the
    hold (`held_line`), no cleanup. While the disk stays full, the next cleanup waits DISK_HOLD_EVERY (10 minutes, owner) from the last
    one, kept in <state>/state/disk-hold.json so it holds across ticks and restarts."""
    if machine in _cleaned:
        return False, held_line
    _cleaned[machine] = True
    if state is None:
        return False, held_line         # no state folder (a bare capacity read): no log and no holds to pass, so no cleanup
    root = Path(state)
    last = root / 'state' / 'disk-hold.json'
    try:
        stamps = json.loads(last.read_text())
        stamps = stamps if isinstance(stamps, dict) else {}
    except (OSError, ValueError):
        stamps = {}
    now = time.time()
    if now - float(stamps.get(machine) or 0) < DISK_HOLD_EVERY:
        return False, held_line         # cleaned less than 10 minutes ago and still full: wait (never every minute)
    if not dry_run:
        try:
            last.parent.mkdir(parents=True, exist_ok=True)
            last.write_text(json.dumps({**stamps, machine: now}))
        except OSError:
            pass                        # a full disk may refuse the stamp; the cleanup still runs and never fails the tick
    root.mkdir(parents=True, exist_ok=True)
    held = holds(root)
    with (root / 'wt-cap.log').open('a') as log:
        run_machine(machine, config.machines[machine], root, held, log, dry_run)
        allowed, line = ask()
        if disk_held(allowed, line):
            run_machine(machine, config.machines[machine], root, held, log, dry_run, disk_hold=True)
            allowed, line = ask()
    print(f'dispatch: {machine} held for disk, cleaned; gate now: {line}', file=sys.stderr, flush=True)
    return allowed, line
