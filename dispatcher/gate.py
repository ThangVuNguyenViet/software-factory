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


def locked_json(path: Path):
    """A context manager for a JSON file that the tick and housekeeping both update (ADR 0036: they run at once). It holds an flock on
    <path>.lock, yields the data (a dict; {} when missing or unreadable), and writes it back by rename on exit, so a reader never sees half a
    file and neither writer loses the other's rows. Keep slow work (gh calls) outside it."""
    import contextlib
    import fcntl
    import os

    @contextlib.contextmanager
    def held():
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path.with_name(path.name + '.lock'), 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                data = {}
            data = data if isinstance(data, dict) else {}
            yield data
            tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(data, indent=1, sort_keys=True))
            tmp.replace(path)
    return held()


def orca_rows(config) -> Optional[list]:
    """Every worker row of the dispatcher's Runs (worker-list --full, connected machines included), flattened (flat_rows); None when Orca
    cannot say (then no skipping). The rows answer each worker's state for the whole tick (workers.status_from_rows, sf#774)."""
    rows = []
    for run in sorted({m.run for m in config.machines.values() if m.run}):
        cursor = None
        for _ in range(20):
            cmd = ['orca', 'orchestration', 'worker-list', '--run', run, '--include-remote', '--limit', '100', '--json', '--full']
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
            cursor = data.get('nextCursor') or (data.get('page') or {}).get('nextCursor')
            if not cursor:
                break
    return flat_rows(rows)


def flat_rows(raw: list) -> list:
    """worker-list --full rows -> one flat row per dispatch with what worker-show says (sf#774): dispatchId, taskId, runId, state, stage,
    liveness, outcome, terminal, workspace, host, and handedOnTo, rebuilt from the owner row's priorOwnerDispatchIds (oldest first: each
    one handed on to the next, the last to the owner). Checked against worker-show on 45 workers on 7 Dec 2026: the same Status for all.
    A concise row (no projection) is kept as it is."""
    out, handed = [], {}
    for r in raw:
        p = r.get('projection')
        if not isinstance(p, dict):
            out.append(r)
            continue
        prior = list((r.get('resource') or {}).get('priorOwnerDispatchIds') or [])
        chain = prior + [r.get('dispatchId')]
        handed.update({a: b for a, b in zip(chain, chain[1:]) if a and b})
        out.append({'dispatchId': r.get('dispatchId'), 'taskId': r.get('taskId'), 'runId': r.get('runId'), 'state': r.get('workerState'),
                    'stage': (p.get('stage') or {}).get('detail'), 'liveness': (p.get('liveness') or {}).get('verdict'),
                    'outcome': p.get('outcome'), 'terminal': r.get('agentTerminalHandle'), 'workspace': (p.get('workspace') or {}).get('id'),
                    'host': (p.get('host') or {}).get('id')})
    for row in out:
        if row.get('dispatchId') in handed:
            row['handedOnTo'] = handed[row['dispatchId']]
    known = {row.get('dispatchId') for row in out}
    out += [{'dispatchId': a, 'handedOnTo': b} for a, b in handed.items() if a not in known]     # a hand-on whose own row is on a later page
    return out


class Phases:
    """How long each part of one tick took (ADR 0037): seconds per part, the tasks that took SLOW_TASK seconds or more, and the total."""
    SLOW_TASK = 2.0

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.started = clock()
        self.parts, self.slow = {}, {}

    def part(self, name: str):
        import contextlib

        @contextlib.contextmanager
        def timed():
            t0 = self.clock()
            try:
                yield
            finally:
                self.parts[name] = round(self.parts.get(name, 0.0) + self.clock() - t0, 3)
        return timed()

    def task(self, task_id: str, seconds: float) -> None:
        if seconds >= self.SLOW_TASK:
            self.slow[task_id] = round(seconds, 3)

    def row(self) -> dict:
        return {'parts': dict(self.parts), 'slow_tasks': dict(self.slow), 'seconds': round(self.clock() - self.started, 3)}


TAIL = 512 * 1024       # bytes of the log the tick reads back: far more than 15 minutes of lines
SLOW_GAP = 90           # a gap over this many seconds is slow (ADR 0037)
SLOW_FOR = 15 * 60      # ... and slow for this long files one fix issue


def last_tick_start(state: Path) -> Optional[float]:
    """When the previous tick line started (its `started`), for the next line's gap."""
    rows = [r for r in _rows(state, time.time() - 3600, tail=TAIL) if r.get('kind') == 'tick' and r.get('started')]
    return float(rows[-1]['started']) if rows else None


def recent_ticks(state: Path, now: float) -> list:
    return [r for r in _rows(state, now - SLOW_FOR - 3600, tail=TAIL) if r.get('kind') == 'tick']


def slow_part(rows: list, now: float) -> Optional[str]:
    """The slowest part (most seconds summed) when every tick of the last SLOW_FOR seconds had a gap over SLOW_GAP and those ticks span
    the whole window (the first slow one started SLOW_FOR - SLOW_GAP seconds ago or earlier); else None."""
    ticks = [r for r in rows if r.get('kind') == 'tick' and r.get('started') is not None and r.get('gap') is not None]
    window = [r for r in ticks if now - float(r['started']) <= SLOW_FOR]
    if not window or any(float(r['gap']) <= SLOW_GAP for r in window):
        return None
    if now - min(float(r['started']) - float(r['gap']) for r in window) < SLOW_FOR:
        return None         # the slow spell is shorter than the window
    total = {}
    for r in window:
        for name, sec in (r.get('parts') or {}).items():
            total[name] = total.get(name, 0.0) + float(sec)
    return max(total, key=total.get) if total else 'unknown'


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


def _rows(state: Path, since: float, tail: Optional[int] = None) -> list:
    """The log's rows since `since`; with `tail`, read only the file's last `tail` bytes (the tick reads its own recent lines each minute,
    and the log grows for ever)."""
    try:
        with (Path(state) / 'state' / 'wakeups.jsonl').open('rb') as f:
            if tail:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - tail))
            lines = f.read().decode(errors='replace').splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get('at', 0) >= since:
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
    parts = {}
    for r in ticks:
        for name, sec in (r.get('parts') or {}).items():
            parts.setdefault(name, []).append(float(sec))
    slowest = {name: {'median': _median(v), 'worst': max(v)} for name, v in sorted(parts.items(), key=lambda kv: -_median(kv[1]))}
    gaps = [float(r['gap']) for r in ticks if r.get('gap') is not None]
    return {'ticks': len(ticks), 'slowest_parts': slowest, 'gap': {'median': _median(gaps), 'worst': max(gaps)} if gaps else None,
            'quiet_ticks': sum(1 for r in ticks if not r.get('woke')),
            'skipped_task_ticks': sum(r.get('skipped', 0) for r in ticks), 'checked_task_ticks': sum(r.get('checked', 0) for r in ticks),
            'wake_ups': len(wakes), 'classifier_calls': sum(1 for r in wakes if r['kind'] == 'classify'), 'per_task': per_task}


def _median(values: list) -> float:
    v = sorted(values)
    n = len(v)
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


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
