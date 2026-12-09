"""The sweep (ADR 0035, sf#790): brother-vm ran out of memory on 7 Dec with 83 day-old grill-with-ui servers and settled pi workers still
running; wt-cap removes worktrees only, never processes. Each machine sweeps itself from its own timer (`dispatch sweep`, a systemd user
timer or a launchd agent that bin/sf-install puts there: item 7), so the sweep still runs when the Mac cannot reach the machine.

A sweep reads the open tasks itself (GitHub, through the issue cache) and hands libexec/proc-reap the holds on stdin: the open tasks
(their worktrees' workers and processes and their review sessions stay), their grill sessions and the pages that wait on the owner (their
servers stay), the workers of open tasks and GOD's deep-dive sessions (never released), the repos the dispatcher tracks (other repos'
worktrees are not ours) and dispatcher.yaml's allow-list (item 11). The waiting pages and deep dives are known only on the Mac: its
housekeeping pushes its holds to every machine (`push`), and a sweep adds a push under an hour old. A sweep that can read neither the
open tasks nor a fresh push runs proc-reap with no holds, which ends only finished or gone grill sessions. Output is kept in
<state>/proc-reap.log, trimmed to its last lines."""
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
PUSHED = 'reap-holds.json'          # in the state folder (~/.orca/bots/god on every machine)
PUSH_FRESH = 3600                   # a push older than this is not used
LOG_LINES = 2000


def holds(config, state: Path, tasks=None) -> Optional[dict]:
    """{tasks, sessions, dispatches, repos, allow} that stay, or None when the open tasks cannot be read."""
    if tasks is None:
        try:
            tasks = ledger.load(config.repos, config, cache=Path(state) / 'state' / 'issue-cache')
        except Exception as err:        # noqa: BLE001 -- without the open tasks nothing is known to be safe
            print(f'dispatch: sweep: open tasks unread: {type(err).__name__}: {err}', file=sys.stderr, flush=True)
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
            'dispatches': sorted({w.dispatch for t in tasks for w in t.workers} | set(deep)),
            'repos': sorted({r.split('/')[-1] for r in config.repos}),
            'allow': list(config.sweep_allow)}


def merge(*parts) -> Optional[dict]:
    """The union of several holds; None when there are none."""
    parts = [p for p in parts if p]
    if not parts:
        return None
    out = {}
    for key in ('tasks', 'sessions', 'dispatches', 'repos', 'allow'):
        if any(key in p for p in parts):
            out[key] = sorted({v for p in parts for v in p.get(key, [])})
    return out


def pushed(state: Path, now: Optional[float] = None) -> Optional[dict]:
    """The Mac's last push to this machine, when it is under PUSH_FRESH old."""
    f = Path(state) / PUSHED
    try:
        if (now or time.time()) - f.stat().st_mtime >= PUSH_FRESH:
            return None
        data = json.loads(f.read_text())
        return data if isinstance(data, dict) else None
    except (OSError, ValueError):
        return None


def push(config, state: Path, skip=(), tasks=None) -> dict:
    """The Mac's housekeeping: its holds to every reachable machine (over ssh) and to its own state folder. {machine: ok}."""
    state = Path(state)
    held = holds(config, state, tasks)
    if held is None:
        return {}
    text = json.dumps(held)
    out = {}
    for name in config.machines:
        if name in skip:
            continue
        if name == 'local':
            state.mkdir(parents=True, exist_ok=True)
            (state / PUSHED).write_text(text)
            out[name] = True
            continue
        cmd = ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=10', name,
               f'mkdir -p ~/.orca/bots/god && cat > ~/.orca/bots/god/{PUSHED}.tmp && mv ~/.orca/bots/god/{PUSHED}.tmp ~/.orca/bots/god/{PUSHED}']
        try:
            done = subprocess.run(cmd, input=text, capture_output=True, text=True, check=False, timeout=60)
            out[name] = done.returncode == 0
            err = done.stderr
        except (OSError, subprocess.TimeoutExpired) as e:
            out[name], err = False, str(e)
        if not out[name]:
            print(f'dispatch: sweep holds to {name}: {err.strip()[:200]}', file=sys.stderr, flush=True)
    return out


def sweep(config, state: Path, dry_run: bool = False, tasks=None) -> list:
    """One sweep of this machine (its timer runs `dispatch sweep`): proc-reap with the holds; the rows it ended."""
    state = Path(state)
    state.mkdir(parents=True, exist_ok=True)
    held = merge(holds(config, state, tasks), pushed(state))
    cmd = [os.environ.get('DISPATCH_PROC_REAP') or str(ROOT / 'libexec' / 'proc-reap'), *(['--holds', '-'] if held else []), '--json',
           *(['--dry-run'] if dry_run else [])]
    try:
        done = subprocess.run(cmd, input=json.dumps(held) if held else '', capture_output=True, text=True, check=False, timeout=900)
        code, text, err = done.returncode, done.stdout, done.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        code, text, err = 1, '', str(e)
    rows = []
    for line in text.splitlines():
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue
    log = state / 'proc-reap.log'
    try:
        old = log.read_text().splitlines()[-LOG_LINES:]
    except OSError:
        old = []
    new = [f'{time.strftime("%Y-%m-%dT%H:%M:%S")} exit={code} ended={len(rows)} holds={"yes" if held else "none"}'] \
        + [f'  {json.dumps(r)}' for r in rows] + [f'  ! {l}' for l in err.strip().splitlines()]
    log.write_text('\n'.join((old + new)[-LOG_LINES:]) + '\n')
    if code:
        print(f'dispatch: sweep: {(err or text).strip()[:200] or "exit " + str(code)}', file=sys.stderr, flush=True)
    return rows
