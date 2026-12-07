"""proc-reap on every machine, each housekeeping round (sf#790): brother-vm ran out of memory on 7 Dec with 83 day-old grill-with-ui
servers and settled pi workers still running; wt-cap removes worktrees only, never processes. The Mac runs libexec/proc-reap; every
other machine runs it over ssh from its own software-factory checkout. The holds go on stdin: the open tasks (their worktrees' workers
and review sessions stay), their grill sessions and the pages that wait on the owner (their servers stay), and the workers of open
tasks and GOD's deep-dive sessions (never released). Holds that cannot be read mean no round: when the open tasks cannot be loaded,
nothing is reaped anywhere. A machine that cannot be reached is skipped. Output is kept in <state>/proc-reap.log."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from . import askpage, ledger, sessions, wtcap

ROOT = Path(__file__).resolve().parent.parent


def holds(config, state: Path, tasks=None) -> Optional[dict]:
    """{tasks, sessions, dispatches} that stay, or None when the open tasks cannot be read."""
    if tasks is None:
        try:
            tasks = ledger.load(config.repos, config, cache=Path(state) / 'state' / 'issue-cache')
        except Exception as err:        # noqa: BLE001 -- without the open tasks nothing is known to be safe
            print(f'dispatch: proc-reap: open tasks unread, nothing reaped: {type(err).__name__}: {err}', file=sys.stderr, flush=True)
            return None
    waiting = wtcap.holds(state)        # task ids of the waiting gate pages and asks, and the session folders of registered owner pages
    try:                                # a waiting grill gate names its session folder too
        waiting += [i['session'] for i in json.loads(askpage.waiting_file(state).read_text()).get('items', []) if i.get('session')]
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    deep = []
    try:
        for line in sessions.log_path(state).read_text().splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get('dispatch'):
                deep.append(row['dispatch'])
    except OSError:
        pass
    return {'tasks': sorted({t.id for t in tasks} | {h for h in waiting if '#' in h}),
            'sessions': sorted({t.artifacts['grill-session'] for t in tasks if t.artifacts.get('grill-session')} | {h for h in waiting if '#' not in h}),
            'dispatches': sorted({w.dispatch for t in tasks for w in t.workers} | set(deep))}


def command(machine: str, dry_run: bool) -> list:
    tail = ['--holds', '-', '--json'] + (['--dry-run'] if dry_run else [])
    if machine == 'local':
        return [os.environ.get('DISPATCH_PROC_REAP') or str(ROOT / 'libexec' / 'proc-reap'), *tail]
    sf = os.environ.get('DISPATCH_REMOTE_SF', wtcap.REMOTE_SF)
    return ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', machine, f'{sf}/libexec/proc-reap ' + ' '.join(tail)]


def run(config, state: Path, dry_run: bool = False, skip=(), tasks=None) -> dict:
    """{machine: [what it ended]}; a machine that failed is said on stderr."""
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    held = holds(config, state, tasks)
    if held is None:
        return {}
    out = {}
    with (state / 'proc-reap.log').open('a') as log:
        for name in config.machines:
            if name in skip:
                continue
            try:
                done = subprocess.run(command(name, dry_run), input=json.dumps(held), capture_output=True, text=True, check=False, timeout=300)
                code, text, err = done.returncode, done.stdout, done.stderr
            except (OSError, subprocess.TimeoutExpired) as e:
                code, text, err = 1, '', str(e)
            rows = []
            for line in text.splitlines():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
            out[name] = rows
            log.write(f'{time.strftime("%Y-%m-%dT%H:%M:%S")} {name} exit={code} ended={len(rows)}\n'
                      + ''.join(f'  {json.dumps(r)}\n' for r in rows) + ''.join(f'  ! {l}\n' for l in err.strip().splitlines()))
            if code:
                print(f'dispatch: proc-reap {name}: {(err or text).strip()[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)
    return out


def push(config, state: Path, skip=(), tasks=None) -> dict:
    return {}


def sweep(config, state: Path, dry_run: bool = False, tasks=None) -> list:
    return []
