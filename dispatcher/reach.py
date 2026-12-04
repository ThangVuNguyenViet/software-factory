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
