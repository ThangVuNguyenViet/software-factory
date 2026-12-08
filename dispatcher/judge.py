"""The sampled judge (#660, from Warp's scorers; owner, 6 Dec 2026): on merge about one task in `sample` gets a judge, a grader worker
that reads the implementor's session transcript, the spec and the diff, and gives two categorical labels with a reason each. The
labels land in <state>/judge.jsonl; a task with a worst label (wasteful, off-spec) is an outlier, and an outlier starts a retro.
The pick is a hash of the task id (salted, so it is not the retro's pick), so a repeated tick gives the same answer."""
from __future__ import annotations

import json
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, Iterable, List, Optional

LABELS = {'efficiency': ('efficient', 'some-waste', 'wasteful'), 'spec-fit': ('fit', 'partial', 'off-spec')}
FILE = 'judge.jsonl'


def sampled(task_id: str, sample: int) -> bool:
    return sample > 0 and zlib.crc32(f'judge:{task_id}'.encode()) % sample == 0


def decide(task, sample: int):
    """(wanted, reason). No judge for a retro task, none without a merged PR, and none without an implementor session: with no
    transcript an efficiency label is a guess, and a guessed outlier would start a retro."""
    if task.retro or not task.artifacts.get('pr') or task.implementor is None:
        return False, ''
    return (True, f'sampled (one in {sample})') if sampled(task.id, sample) else (False, '')


def problems(labels: Dict[str, str]) -> List[str]:
    return [f'{name} must be one of {" | ".join(allowed)}, not {labels.get(name)!r}'
            for name, allowed in LABELS.items() if labels.get(name) not in allowed]


def outliers(labels: Dict[str, str]) -> List[str]:
    """The labels at their worst value."""
    return [name for name, allowed in LABELS.items() if labels.get(name) == allowed[-1]]


def record(state: Path, task_id: str, labels: Dict[str, str], why: Dict[str, str], worker: str = '') -> dict:
    row = {'task': task_id, 'repo': task_id.partition('#')[0], 'labels': dict(labels), 'why': dict(why), 'outlier': outliers(labels),
           'worker': worker, 'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}  # noqa: UP017 (3.9 has no datetime.UTC)
    Path(state).mkdir(parents=True, exist_ok=True)
    with (Path(state) / FILE).open('a') as handle:
        handle.write(json.dumps(row, ensure_ascii=False) + '\n')
    return row


def rows(state: Path) -> List[dict]:
    path = Path(state) / FILE
    out = []
    for line in path.read_text().splitlines() if path.is_file() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def _epoch(at: str) -> float:
    try:
        return datetime.fromisoformat(at).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _well_formed(row) -> bool:
    """A row `record` could have written: an object with a task id and labels that are strings; any other line is left out, never
    allowed to take down the weekly page or `dispatch metrics`."""
    if not isinstance(row, dict) or not isinstance(row.get('task'), str) or not isinstance(row.get('labels'), dict):
        return False
    return all(isinstance(v, str) for v in row['labels'].values())


def summary(state: Path, since_seconds: float = 7 * 86400, now: Optional[float] = None, repos: Iterable[str] = ()) -> dict:
    """Per repo: how many tasks were judged in the window ending `now`, the count of each label, and the outliers (the newest labels
    of each task count, by their own time). Every repo in `repos` is present, with zeros when nothing of it was judged (sf#628)."""
    now = time.time() if now is None else now
    latest = {}
    for row in filter(_well_formed, rows(state)):
        at = _epoch(row.get('at'))
        if now - since_seconds <= at <= now and at >= latest.get(row.get('task'), (0.0, None))[0]:
            latest[row.get('task')] = (at, row)

    def empty():
        return {'judged': 0, **{name: dict.fromkeys(allowed, 0) for name, allowed in LABELS.items()}, 'outliers': []}
    out = {repo: empty() for repo in repos}
    for _, row in latest.values():
        repo = out.setdefault(row.get('repo', ''), empty())
        repo['judged'] += 1
        for name in LABELS:
            value = (row.get('labels') or {}).get(name)
            if value in repo[name]:
                repo[name][value] += 1
        if row.get('outlier'):
            repo['outliers'].append({'task': row['task'], 'labels': row.get('labels'), 'why': row.get('why')})
    return out
