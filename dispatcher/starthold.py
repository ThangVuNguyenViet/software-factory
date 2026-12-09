"""A worker start Orca refused waits before it runs again with the same inputs (role, step, machine, base branch, dispatcher code),
never once a tick: baron#231 and sf#898 ran 137 refused starts on a merged PR's branch in 32 hours (9 Dec 2026). New inputs try at once.
The ledger artifact `start-failed` is "<inputs> <count> <epoch>"; the hold grows with the count, the last one repeating."""
import hashlib
import time

KEY, HOLDS = 'start-failed', (10 * 60, 30 * 60, 60 * 60, 2 * 3600)


class StartHeld(Exception):
    pass


def inputs(task, role, step, machine, code) -> str:
    base = task.artifacts.get('stack-base') if role == 'build' and not task.artifacts.get('stack-retargeted') else ''
    return hashlib.sha256('|'.join([role, step, machine or '', base or '', code or '']).encode()).hexdigest()[:12]


def _read(task) -> tuple:
    try:
        key, count, at = str(task.artifacts.get(KEY) or '').split()
        return key, int(count), float(at)
    except ValueError:
        return '', 0, 0.0


def held(task, key, now=None):
    """Why this start waits, else None."""
    was, count, at = _read(task)
    left = at + HOLDS[min(count, len(HOLDS)) - 1] - (time.time() if now is None else now) if was == key and count > 0 else 0
    return (f'held: its worker start failed {count} time(s) with these inputs; tried again in {max(1, round(left / 60))} min, or at once '
            'when its base, machine or the dispatcher code changes') if left > 0 else None


def failed(task, key, now=None) -> dict:
    was, count, _ = _read(task)
    return {KEY: f'{key} {count + 1 if was == key else 1} {int(time.time() if now is None else now)}'}
