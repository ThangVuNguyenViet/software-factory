"""The worker cap (owner, 2026-11-27, T-72, control 2 of the sf spend retro): at most 4 running workers per repo, and while the Mac has
under 3 GB free at most 3 in all. An extra start is queued, not refused, and starts in order when a slot frees.

    limits() -> dict                          pane/limits.json `workers` (per_repo, mac_when_low_memory, low_memory_gb); change them there
    running(panes) -> [pane]                  the worker tabs still working: a Pane whose status is `running` and whose agent is not idle
                                              (`runpane panes list`: agentStatus `active`/`working`). A Pane that is stopped, or idle with
                                              its report in, is done and holds no slot
    in_repo(pane, repo) -> bool               the Pane's repoName or repoId is `repo`, or the folder name of a path
    free_memory_gb(run) -> float | None       on macOS `vm_stat`: free + inactive + speculative + purgeable pages (what the system can hand out
                                              without paging; the same reading loop/scripts/keeper.py uses); None when unreadable (no low-memory cap)
    room(repo, panes, free_gb, cfg) -> bool   whether one more worker may start in `repo` now
    Queue(path)                               a FIFO kept in one JSON file under flock: put(entry) -> position, entries(), take(entry_id)
    admit(queue, entry, panes, free_gb)       'start' when the entry is first in its repo's queue and room() holds, else it is queued: 'queued'
    drain(queue, panes, free_gb, start)       starts every queued entry that now has room, oldest first, calling start(entry); returns the ids

`panes` and `free_gb` are arguments, never read in here, so the tests inject them. Parses on Python 3.9.
"""

import fcntl
import json
import os
import re
import subprocess
import time
import uuid
from pathlib import Path

LIMITS = Path(__file__).resolve().parent / 'limits.json'
DEFAULTS = {'per_repo': 4, 'mac_when_low_memory': 3, 'low_memory_gb': 3.0}


def limits(path=LIMITS):
    try:
        found = (json.loads(Path(path).read_text()) or {}).get('workers') or {}
    except (OSError, ValueError):
        found = {}
    return {**DEFAULTS, **found}


def repo_key(pane):
    return str(pane.get('repoName') or pane.get('repoId') or '')


def in_repo(pane, repo):
    """Whether a Pane belongs to `repo`: its name, its id or the folder name of a path (what `--repo` takes)."""
    names = {str(pane.get('repoName') or ''), str(pane.get('repoId') if pane.get('repoId') is not None else '')} - {''}
    return str(repo) in names or Path(str(repo)).name in names


def running(panes):
    return [p for p in panes or [] if p.get('status') == 'running' and p.get('agentStatus') != 'idle']


def free_memory_gb(run=subprocess.run):
    try:
        out = run(['vm_stat'], capture_output=True, text=True, check=False, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    size = re.search(r'page size of (\d+) bytes', out)
    pages = {k.strip().lower(): int(v) for k, v in re.findall(r'^([^:\n]+):\s+(\d+)\.', out, re.MULTILINE)}
    if not size:
        return None
    free = sum(pages.get(k, 0) for k in ('pages free', 'pages inactive', 'pages speculative', 'pages purgeable'))
    return free * int(size.group(1)) / 1024**3


def room(repo, panes, free_gb, cfg=None):
    cfg = cfg or limits()
    alive = running(panes)
    if sum(1 for p in alive if in_repo(p, repo)) >= cfg['per_repo']:
        return False
    return not (free_gb is not None and free_gb < cfg['low_memory_gb'] and len(alive) >= cfg['mac_when_low_memory'])


class Queue:
    """The waiting starts, oldest first, in one JSON file; every change holds a flock so two processes never both take one."""

    def __init__(self, path):
        self.path = Path(path)

    def _locked(self, change):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(str(self.path) + '.lock', 'a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                items = json.loads(self.path.read_text()) if self.path.exists() else []
            except ValueError:
                items = []
            result = change(items)
            self.path.write_text(json.dumps(items, indent=1))
            return result

    def entries(self):
        return self._locked(lambda items: list(items))

    def put(self, entry):
        """Appends `entry` (given an id and a time) unless one with its id is queued; returns its 1-based position in the whole queue."""
        entry = {'id': uuid.uuid4().hex[:12], 'queued_at': time.time(), **entry}

        def add(items):
            if not any(i['id'] == entry['id'] for i in items):
                items.append(entry)
            return [i['id'] for i in items].index(entry['id']) + 1

        return self._locked(add), entry['id']

    def take(self, entry_id):
        def remove(items):
            found = [i for i in items if i['id'] == entry_id]
            items[:] = [i for i in items if i['id'] != entry_id]
            return found[0] if found else None

        return self._locked(remove)


def admit(queue, entry, panes, free_gb, cfg=None):
    """'start' when nothing waits ahead in this repo and there is room; else the entry is queued ('queued', position, id)."""
    cfg = cfg or limits()
    ahead = [e for e in queue.entries() if str(e['repo']) == str(entry['repo'])]
    if not ahead and room(entry['repo'], panes, free_gb, cfg):
        return 'start', 0, None
    position, ident = queue.put(entry)
    return 'queued', position, ident


def drain(queue, panes, free_gb, start, cfg=None):
    """Starts queued entries oldest first while there is room for each (a repo at its cap does not hold up another repo). A started
    worker counts against the next one at once. Returns the ids started."""
    cfg = cfg or limits()
    panes = list(panes or [])
    started = []
    for entry in queue.entries():
        if not room(entry['repo'], panes, free_gb, cfg):
            continue
        if queue.take(entry['id']) is None:
            continue
        start(entry)
        panes.append({'status': 'running', 'agentStatus': 'active', 'repoName': str(entry['repo'])})
        started.append(entry['id'])
    return started


def state_path(env=None):
    env = os.environ if env is None else env
    return Path(env.get('SF_WORKER_QUEUE') or Path.home() / '.dsh/state/worker-queue.json')
