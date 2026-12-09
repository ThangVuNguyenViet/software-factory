"""Where the tokens went, from every Pi session on every machine (owner, 7 Dec 2026: "do we know where the leak is, or whether the
tokens are well spent?"). The per-task Spend lines (metrics.py) count only sessions that wrote one, on tasks that moved; this counts
every session file (libexec/session-spend on each machine), so spend that reached no merge, or no task at all, shows as its own line.

Attribution, from the session's cwd only: a dispatcher worktree <repo checkout>/worktrees/<name>/<name>-<n>-<role> is that task and
role; ~/.orca/bots/<bot> is that bot; anything else is an interactive session (the owner's chats and the coordinator).
Flags (facts, no judgement): a worker session woken WAKES or more times in the window, and spend on a task after it closed."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parent.parent
SCANNER = ROOT / 'libexec' / 'session-spend'
WORKTREE = re.compile(r'/worktrees/(?P<name>[^/]+)/(?P=name)-(?P<n>\d+)-(?P<role>[a-z][a-z0-9-]*)/?$')
BOT = re.compile(r'/\.orca/bots/(?P<bot>[^/]+)')
WAKES = 8
AFTER_CLOSE = 3600


def hour_epoch(hour: str) -> float:
    return datetime.strptime(hour, '%Y-%m-%dT%H').replace(tzinfo=timezone.utc).timestamp()


def read_machine(machine: str, since: float, run: Optional[Callable] = None) -> List[dict]:
    """The scanner's rows from one machine ('local' runs it here). An unreachable machine gives no rows and says so."""
    run = run or subprocess.run
    argv = [sys.executable, str(SCANNER), str(since)] if machine == 'local' else \
        ['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', machine, 'python3', '-', str(int(since))]
    try:
        done = run(argv, input=None if machine == 'local' else SCANNER.read_text(), capture_output=True, text=True, timeout=300, check=False)
    except (OSError, subprocess.TimeoutExpired) as err:
        print(f'dispatch: spend: {machine}: {str(err)[:200]}', file=sys.stderr, flush=True)
        return []
    if done.returncode != 0:
        print(f'dispatch: spend: {machine}: {(done.stderr or done.stdout).strip()[:200]}', file=sys.stderr, flush=True)
        return []
    try:
        return [dict(r, machine=machine) for r in json.loads(done.stdout or '[]')]
    except ValueError:
        return []


def who(cwd: str, repos: Iterable[str]) -> dict:
    """{'kind': 'task'|'bot'|'interactive', 'task', 'role', 'repo'} from the session's cwd."""
    m = WORKTREE.search(cwd or '')
    if m:
        full = next((r for r in repos if r.rsplit('/', 1)[-1] == m['name']), m['name'])
        return {'kind': 'task', 'task': f'{full}#{m["n"]}', 'role': m['role'], 'repo': full}
    b = BOT.search(cwd or '')
    if b:
        return {'kind': 'bot', 'task': None, 'role': b['bot'], 'repo': None}
    return {'kind': 'interactive', 'task': None, 'role': 'interactive', 'repo': None}


def family(model: str) -> str:
    return next((f for f in ('opus', 'sonnet', 'haiku', 'fable', 'gemini', 'gpt') if f in (model or '')), model or 'unknown')


def _add(d: dict, key, usd: float):
    d[key] = round(d.get(key, 0.0) + usd, 4)


def summarize(rows: List[dict], since: float, until: float, repos: Iterable[str], merged: Iterable[str] = (),
              closed: Optional[Dict[str, float]] = None) -> dict:
    """The window's spend by model, machine, role, repo and task, with what reached a merge, and the flags."""
    merged, closed, repos = set(merged), closed or {}, list(repos)
    by = {k: {} for k in ('model', 'machine', 'role', 'repo', 'kind')}
    tasks: Dict[str, dict] = {}
    many_wakes, after_close = [], {}
    total = 0.0
    for r in rows:
        w = who(r.get('cwd', ''), repos)
        usd, wakes, last = 0.0, 0, 0.0
        for hour, models in (r.get('hours') or {}).items():
            t = hour_epoch(hour)
            if not since <= t < until:
                continue
            for model, (cost, _turns, _out) in models.items():
                usd += cost
                _add(by['model'], family(model), cost)
                if w['task'] and w['task'] in closed and t >= closed[w['task']] + AFTER_CLOSE:
                    _add(after_close, w['task'], cost)
            last = max(last, t)
        for hour, n in (r.get('wakes') or {}).items():
            if since <= hour_epoch(hour) < until:
                wakes += n
        if usd <= 0 and not wakes:
            continue
        total += usd
        _add(by['machine'], r.get('machine', 'local'), usd)
        _add(by['role'], w['role'], usd)
        _add(by['kind'], w['kind'], usd)
        if w['repo']:
            _add(by['repo'], w['repo'], usd)
        if w['task']:
            t = tasks.setdefault(w['task'], {'task': w['task'], 'usd': 0.0, 'sessions': 0, 'merged': w['task'] in merged})
            t['usd'] = round(t['usd'] + usd, 4)
            t['sessions'] += 1
            if wakes >= WAKES:
                many_wakes.append({'task': w['task'], 'role': w['role'], 'machine': r.get('machine', 'local'), 'wakes': wakes,
                                   'usd': round(usd, 2), 'file': r.get('file')})
    on_tasks = sum(t['usd'] for t in tasks.values())
    to_merge = sum(t['usd'] for t in tasks.values() if t['merged'])
    order = lambda d: dict(sorted(d.items(), key=lambda kv: -kv[1]))      # noqa: E731
    return {'total': round(total, 2), 'reached_merge': round(to_merge, 2), 'tasks_not_merged': round(on_tasks - to_merge, 2),
            'no_task': round(total - on_tasks, 2), 'merged_prs': len([t for t in tasks.values() if t['merged']]),
            'per_merged_pr': round(to_merge / max(1, len([t for t in tasks.values() if t['merged']])), 2),
            **{f'by_{k}': order(v) for k, v in by.items()},
            'top_tasks': sorted(tasks.values(), key=lambda t: -t['usd'])[:15],
            'many_wakes': sorted(many_wakes, key=lambda x: -x['wakes'])[:15],
            'after_close': order(after_close)}


def gather(config, since: float, until: float, merged: Iterable[str], closed: Dict[str, float], read: Optional[Callable] = None) -> dict:
    from concurrent.futures import ThreadPoolExecutor
    read = read or read_machine
    machines = list(config.machines) or ['local']
    with ThreadPoolExecutor(max_workers=len(machines)) as pool:
        rows = [r for got in pool.map(lambda m: read(m, since), machines) for r in got]
    return summarize(rows, since, until, config.repos, merged, closed)
