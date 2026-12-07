"""A machine that cannot be reached (ssh fails) is skipped for placement and said once per hour; it never fails the tick (#606).
Local is always reachable. One probe per machine per process (a tick reads capacity several times)."""
from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

SAY_EVERY = 3600
_cache: dict = {}


def probe(machine: str) -> Tuple[bool, str]:
    """(reachable, why not): `ssh <machine> true`. The Windows machine's ssh default shell is wsl.exe, so this runs in its WSL too."""
    if machine == 'local':
        return True, ''
    if machine in _cache:
        return _cache[machine]
    try:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', machine, 'true'], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, timeout=30)
        got = (True, '') if done.returncode == 0 else (False, (done.stderr or done.stdout).strip()[:200] or f'ssh exit {done.returncode}')
    except (OSError, subprocess.TimeoutExpired) as err:
        got = (False, str(err)[:200])
    _cache[machine] = got
    return got


def forget() -> None:
    _cache.clear()


def short(why: str) -> str:
    low = why.lower()
    if 'refused' in low:
        return 'ssh refused'
    if 'timed out' in low or 'timeout' in low:
        return 'ssh timed out'
    if 'could not resolve' in low or 'name or service' in low:
        return 'host not found'
    return why.splitlines()[0][:80] if why else 'ssh failed'


def offline(config, say: bool = True) -> dict:
    """The machines in dispatcher.yaml that do not answer ssh this round (probed afresh), {machine: why}. Each is one line on stderr
    ("my-pc offline: ssh refused"); no drift check, sync, install or wt-cap runs against it and no work is placed there until it answers."""
    forget()
    out = {}
    for name in config.machines:
        ok, why = probe(name)
        if not ok:
            out[name] = short(why)
            if say:
                print(f'dispatch: {name} offline: {out[name]}', file=sys.stderr, flush=True)
    return out


def say_once(machine: str, why: str, state: Optional[Path], now: Optional[float] = None) -> bool:
    """Say on stderr that the machine is skipped, at most once an hour (a marker file in <state>/unreachable). True when said."""
    now = time.time() if now is None else now
    mark = Path(state) / 'unreachable' / machine if state else None
    if mark is not None:
        try:
            if now - float(mark.read_text()) < SAY_EVERY:
                return False
        except (OSError, ValueError):
            pass
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(now))
    print(f'dispatch: machine {machine} is unreachable and skipped: {why}', file=sys.stderr, flush=True)
    return True


def mark_down(machine: str, why: str, state: Optional[Path], now: Optional[float] = None) -> None:
    """STUB(sf#731)"""


def down(machine: str) -> bool:
    """STUB(sf#731)"""
    return False


def back_up(machine: str, state: Optional[Path]) -> None:
    """STUB(sf#731)"""


def outages(state: Optional[Path], now: Optional[float] = None, after_minutes: int = 30, tasks: Optional[dict] = None) -> list:
    """STUB(sf#731)"""
    return []
