"""#578: the workflow's rules and skills are the same on every machine. The Mac is the source (ADR 0009); every other machine in
dispatcher.yaml gets each `sync:` path by rsync on every tick, and `dispatch doctor` reports what differs. No model call.
A machine that cannot be reached is said on stderr and never fails the tick."""
from __future__ import annotations

import os
import subprocess
import sys
from typing import List, Tuple


def _argv(machine: str, path: str, dry_run: bool, itemize: bool) -> list:
    src = os.path.expanduser(path)
    slash = '/' if os.path.isdir(src) else ''
    # -L: copy what a symlink points to. The Mac's skills are symlinks (some absolute, into /Users/...), which would arrive broken on
    # another machine or clash with the real folder already there. -c: compare content, not mtimes, so a touched file is no drift.
    flags = '-aL' + ('n' if dry_run else '') + 'c'
    return ['rsync', flags, *(['--itemize-changes'] if itemize else []), src + slash, f'{machine}:{path}{slash}']


def remotes(config, skip=()) -> list:
    return [m for m in config.machines if m != 'local' and m not in skip]


def push(config, dry_run: bool = False, skip=()) -> List[Tuple[str, str, int, str]]:
    """Copy every sync path to every other machine (an offline one is skipped). (machine, path, exit code, rsync's lines), one row per pair."""
    rows = []
    for machine in remotes(config, skip):
        for path in config.sync:
            rows.append((machine, path, *_run(_argv(machine, path, dry_run, True))))
    return rows


def drift(config, skip=()) -> List[str]:
    """One line per path that differs on a machine, or cannot be compared; empty when every machine matches."""
    lines = []
    for machine, path, code, text in push(config, dry_run=True, skip=skip):
        if code:
            lines.append(f'{machine}: {path}: cannot compare ({text[:120] or "exit " + str(code)})')
        elif text.strip():
            lines.append(f'{machine}: {path}: differs ({len(text.strip().splitlines())} files)')
    return lines


def run(config, dry_run: bool = False, skip=()) -> None:
    for machine, path, code, text in push(config, dry_run, skip):
        if code:
            print(f'dispatch: sync {machine} {path}: {text[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)


def _run(cmd) -> Tuple[int, str]:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=300)
        return done.returncode, (done.stdout + done.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as err:
        return 1, str(err)
