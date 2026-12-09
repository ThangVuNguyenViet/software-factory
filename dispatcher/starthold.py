"""A worker start that Orca refused is not tried again every tick with the same inputs (sf#895 follow-up, 9 Dec 2026).

baron#231 and software-factory#898 kept a dead stack base (a merged PR's branch): every 1-minute tick ran the same `worker-start
--base-branch origin/<gone branch>`, Orca refused it with "Could not refresh base ref", and each try left one more failed Orca task
and failure mail (137 in 32 hours). The stale base itself is fixed where it was made (stack.plan re-plans each start, PR #912); this
is the shared cause under it: nothing stopped a start that fails the same way from being retried at once, forever.

The task's ledger keeps one artifact, `start-failed`: "<inputs> <count> <epoch>". The inputs are what decides the start (role, step,
machine, base branch, the dispatcher code that runs). With the same inputs the next try waits HOLDS[count - 1] seconds (the last
one repeating); any change to them (a re-planned base, a new machine, merged dispatcher code) tries at once. A start that works
clears the artifact."""
from __future__ import annotations

import hashlib
import time
from typing import Optional

KEY = 'start-failed'
HOLDS = (10 * 60, 30 * 60, 60 * 60, 2 * 3600)


class StartHeld(Exception):
    """The start failed with these same inputs a moment ago: the task waits, and no worker-start runs this tick."""


def inputs(task, role: str, step: str, machine: str, code: str) -> str:
    """What decides a start, as a short digest. The base branch is the one workers.start passes (ADR 0028)."""
    base = task.artifacts.get('stack-base') if role == 'build' and not task.artifacts.get('stack-retargeted') else ''
    return hashlib.sha256('|'.join([role, step, machine or '', base or '', code or '']).encode()).hexdigest()[:12]


def _read(task) -> tuple:
    try:
        key, count, at = str(task.artifacts.get(KEY) or '').split()
        return key, int(count), float(at)
    except ValueError:
        return '', 0, 0.0


def held(task, key: str, now: Optional[float] = None) -> Optional[str]:
    """Why this start waits, else None (no failure recorded, other inputs, or its hold is over)."""
    was, count, at = _read(task)
    if was != key or count < 1:
        return None
    hold = HOLDS[min(count, len(HOLDS)) - 1]
    left = at + hold - (time.time() if now is None else now)
    if left <= 0:
        return None
    return (f'held: its worker start failed {count} time{"s" if count > 1 else ""} with these inputs; tried again in '
            f'{max(1, round(left / 60))} min, or at once when its base, machine or the dispatcher code changes')


def failed(task, key: str, now: Optional[float] = None) -> dict:
    """The artifact to record after a refused start: the count goes up for the same inputs, else starts at 1."""
    was, count, _ = _read(task)
    return {KEY: f'{key} {count + 1 if was == key else 1} {int(time.time() if now is None else now)}'}


def cleared(task) -> dict:
    return {KEY: None} if task.artifacts.get(KEY) else {}
