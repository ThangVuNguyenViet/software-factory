"""The tick's change gate (owner, 5 Dec 2026: "make the gate stronger"). The tick wakes a model only when code finds work, so a task whose
facts did not change since a tick that only waited is not ticked again. Its fingerprint is what the tick reads of it: the issue (updatedAt,
labels, comment count, newest comment), the PR head, and the Orca state of every worker in its workspaces. A full pass every FULL_EVERY
seconds ignores the fingerprints, so a missed change is still caught (the poll stays the truth). Every model wake-up (start, resume, send,
classifier call) and every tick is a line in <state>, read by `dispatch stats`. Plain code, no model call."""
from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Optional

FULL_EVERY = 15 * 60
QUIET = ('wait', 'gate-open')        # actions that change nothing: a task whose tick did only these may be skipped next time


def _file(state: Path) -> Path:
    return Path(state) / 'state' / 'fingerprints.json'


def load(state: Path) -> dict:
    try:
        data = json.loads(_file(state).read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(state: Path, data: dict) -> None:
    path = _file(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def orca_rows(config) -> Optional[list]:
    """Every worker row of the dispatcher's Runs (worker-list, connected machines included); None when Orca cannot say (then no skipping)."""
    rows = []
    for run in sorted({m.run for m in config.machines.values() if m.run}):
        cursor = None
        for _ in range(20):
            cmd = ['orca', 'orchestration', 'worker-list', '--run', run, '--include-remote', '--limit', '100', '--json']
            if cursor:
                cmd += ['--cursor', cursor]
            try:
                done = subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=60)
                data = json.loads(done.stdout).get('result') or {}
            except (OSError, ValueError, subprocess.TimeoutExpired, AttributeError):
                return None
            if done.returncode:
                return None
            rows += data.get('workers') or []
            cursor = data.get('nextCursor')
            if not cursor:
                break
    return rows


def flat_rows(raw: list) -> list:
    return raw      # STUB(sf#774)


class Phases:
    def __init__(self, clock=time.monotonic):
        self.clock = clock

    def part(self, name: str):
        import contextlib
        return contextlib.nullcontext()     # STUB(sf#774)

    def task(self, task_id: str, seconds: float) -> None:
        pass

    def row(self) -> dict:
        return {}


def slow_part(rows: list, now: float) -> Optional[str]:
    return None     # STUB(sf#774)


def pr_heads(repos) -> dict:
    """repo -> {pr number: [head sha, mergeable]} for the open PRs of the repos that have tasks with a PR (one gh call each). GitHub's
    mergeable state is in the fingerprint so a PR waiting at the merge gate is ticked again when main moves under it and it conflicts
    (the pre-merge check, ADR 0031); with neither its head nor that state changed, the tick may skip it."""
    from .ledger import gh, GhError
    out = {}
    for repo in repos:
        try:
            out[repo] = {str(p['number']): [p.get('headRefOid'), p.get('mergeable')]
                         for p in json.loads(gh('pr', 'list', '-R', repo, '--state', 'open', '--limit', '200',
                                                '--json', 'number,headRefOid,mergeable') or '[]')}
        except (GhError, ValueError, TypeError, KeyError):
            out[repo] = None
    return out


def _mine(task, row) -> bool:
    if any(row.get('dispatchId') == w.dispatch for w in task.workers):
        return True
    where = str(row.get('workspace') or '').rsplit('/', 1)[-1]
    return where.startswith(f'{task.repo.split("/")[-1]}-{task.number}-')


def fingerprint(task, heads: dict, rows: list, tasks=()) -> str:
    pr = str(task.artifacts.get('pr') or '').rsplit('/', 1)[-1]
    repo_heads = heads.get(task.repo) if heads else None
    head = (repo_heads or {}).get(pr) if pr else ''
    workers = sorted((r.get('dispatchId'), r.get('state'), r.get('liveness'), r.get('stage'), r.get('outcome')) for r in rows if _mine(task, r))
    from . import stack       # a task blocked by (or stacked on) another looks again when that one changes (ADR 0028)
    text = json.dumps([task.seen, head if repo_heads is not None else '?', workers] + ([stack.fingerprint_part(task, tasks)] if tasks else []),
                      default=str)
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def skip(data: dict, task_id: str, fp: str) -> bool:
    kept = (data.get('tasks') or {}).get(task_id) or {}
    return kept.get('fp') == fp and kept.get('quiet') is True


def full_due(data: dict, now: float) -> bool:
    return now - float(data.get('full_at') or 0) >= FULL_EVERY


# ---- the log of wake-ups and ticks, for `dispatch stats`

def log(state: Path, kind: str, **row) -> None:
    try:
        path = Path(state) / 'state' / 'wakeups.jsonl'
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open('a') as f:
            f.write(json.dumps({'at': time.time(), 'kind': kind, **row}) + '\n')
    except OSError:
        pass


def _rows(state: Path, since: float) -> list:
    try:
        lines = (Path(state) / 'state' / 'wakeups.jsonl').read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('at', 0) >= since:
            out.append(row)
    return out


def stats(state: Path, since_seconds: float, now: Optional[float] = None) -> dict:
    rows = _rows(state, (now or time.time()) - since_seconds)
    ticks = [r for r in rows if r['kind'] == 'tick']
    wakes = [r for r in rows if r['kind'] in ('start', 'resume', 'send', 'classify')]
    per_task = {}
    for r in wakes:
        t = per_task.setdefault(r.get('task') or '-', {'wake_ups': 0, 'sessions': 0, 'classifier': 0})
        t['wake_ups'] += 1
        t['sessions'] += r['kind'] == 'start'
        t['classifier'] += r['kind'] == 'classify'
    return {'ticks': len(ticks), 'quiet_ticks': sum(1 for r in ticks if not r.get('woke')),
            'skipped_task_ticks': sum(r.get('skipped', 0) for r in ticks), 'checked_task_ticks': sum(r.get('checked', 0) for r in ticks),
            'wake_ups': len(wakes), 'classifier_calls': sum(1 for r in wakes if r['kind'] == 'classify'), 'per_task': per_task}


def mail_turns(state: Path, since_seconds: float, now: Optional[float] = None) -> dict:
    """Worker mail per Pi session outside GOD's chat (hooks/pi/worker-mail-filter.ts): how many took a model turn and how many the filter
    dropped (owner, 6 Dec 2026: the cost of worker mail must be visible)."""
    since = (now or time.time()) - since_seconds
    out = {}
    try:
        lines = (Path(state) / 'state' / 'mail-turns.jsonl').read_text().splitlines()
    except OSError:
        return out
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if float(r.get('at') or 0) < since:
            continue
        row = out.setdefault(r.get('session') or '-', {'turns': 0, 'dropped': 0})
        row['turns' if r.get('turn') else 'dropped'] += 1
    return out


def parse_since(text: str) -> float:
    unit = {'s': 1, 'm': 60, 'h': 3600, 'd': 86400}
    text = (text or '24h').strip()
    return float(text[:-1]) * unit[text[-1]] if text[-1] in unit else float(text)
