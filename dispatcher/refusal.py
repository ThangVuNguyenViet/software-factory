"""Workers the AI account refused (sf#881, ADR 0043). A worker's turn that ended because the AI provider refused the model call for its
machine's account (fixes.REFUSED) is waited out: nothing is asked and nothing filed; the tick resumes the same worker every 15 minutes,
and after 30 minutes the machine is one line on the owner's waiting list, gone when no worker there waits. Shaped like reach.py's outage
record (ADR 0034): one file per machine, <state>/refused/<machine>.json = {"since": first refused, "workers": {dispatch: {"task", "at"}}},
where "at" is the refusal or the last resume. Plain code, no model call."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Optional


def _folder(state: Path) -> Path:
    return Path(state) / 'refused'


def _records(state: Path) -> dict:
    """{machine: record} for every machine with a waiting worker."""
    out = {}
    folder = _folder(state)
    for path in sorted(folder.glob('*.json')) if folder.is_dir() else []:
        try:
            got = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if isinstance(got, dict) and got.get('workers'):
            out[path.stem] = got
    return out


def _save(state: Path, machine: str, record: dict) -> None:
    path = _folder(state) / f'{machine}.json'
    if not record.get('workers'):
        try:
            path.unlink()
        except OSError:
            pass
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f'.{path.name}.{os.getpid()}')
    part.write_text(json.dumps(record))
    os.replace(part, path)          # the router's event and the tick both write it: a reader never sees half a record


def note(state: Path, machine: str, dispatch: str, task: Optional[str] = None, now: Optional[float] = None) -> None:
    """A worker on `machine` was refused. The machine's first-refused time is kept; a worker already waiting keeps its last resume time,
    so a refused resume does not push the next one back."""
    now = time.time() if now is None else now
    record = _records(state).get(machine) or {'since': now, 'workers': {}}
    record['workers'].setdefault(dispatch, {'task': task, 'at': now})
    _save(state, machine, record)


def due(state: Path, now: Optional[float] = None, every_minutes: int = 15) -> list:
    """The dispatch ids whose refusal or last resume is at least `every_minutes` old."""
    now = time.time() if now is None else now
    return [d for record in _records(state).values() for d, w in record['workers'].items()
            if now - float(w.get('at') or 0) >= every_minutes * 60]


def resumed(state: Path, dispatch: str, now: Optional[float] = None) -> None:
    now = time.time() if now is None else now
    for machine, record in _records(state).items():
        if dispatch in record['workers']:
            record['workers'][dispatch]['at'] = now
            _save(state, machine, record)


def cleared(state: Path, dispatch: Optional[str]) -> None:
    """The worker answered with something that is not a refusal, or its turn runs again: it leaves the wait. A machine with no worker
    left loses its line."""
    for machine, record in _records(state).items():
        if dispatch in record['workers']:
            del record['workers'][dispatch]
            _save(state, machine, record)


def lines(state: Path, now: Optional[float] = None, after_minutes: int = 30) -> list:
    """[{machine, since, tasks}]: the machines refused for `after_minutes` or more, for the owner's waiting list."""
    now = time.time() if now is None else now
    out = []
    for machine, record in _records(state).items():
        since = float(record.get('since') or now)
        if now - since >= after_minutes * 60:
            tasks = {w.get('task') or d for d, w in record['workers'].items()}
            out.append({'machine': machine, 'since': since, 'tasks': len(tasks)})
    return out
