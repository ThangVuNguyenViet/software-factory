"""A machine that cannot be reached (ssh fails) is skipped for placement and said once per hour; it never fails the tick (#606).
Local is always reachable. One probe per machine per process (a tick reads capacity several times)."""
from __future__ import annotations

import json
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
    if machine in _down:            # its Orca does not answer this tick (sf#731): no work goes there, whatever ssh says
        return False, f'its Orca does not answer: {_down[machine].splitlines()[0][:120] if _down[machine] else "no answer"}'
    return ssh(machine)


def ssh(machine: str) -> Tuple[bool, str]:
    """`ssh <machine> true`, once per tick (cached until forget()), whatever its Orca does."""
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
    _down.clear()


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



# ---- Orca outages (sf#731, ADR 0034) ------------------------------------------------------------------------------------------------
# A machine whose Orca does not answer (workers.MachineDown) is down for the rest of the tick: one failed call per machine per tick, its
# tasks wait, nothing is placed there. When it went down is kept in <state>/unreachable/<machine>.since across ticks, for the owner's
# waiting-list line after 30 minutes; a tick in which the machine is not down clears it.

_down: dict = {}


def _since(machine: str, state: Optional[Path]) -> Optional[Path]:
    return Path(state) / 'unreachable' / f'{machine}.since' if state else None


def mark_down(machine: str, why: str, state: Optional[Path], now: Optional[float] = None) -> None:
    """This tick: the machine's Orca does not answer. The first time it went down is kept; said at most once an hour."""
    now = time.time() if now is None else now
    first = machine not in _down
    _down[machine] = why
    mark = _since(machine, state)
    if mark is not None and not mark.exists():
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text(str(now))
    if first:
        say_once(machine, f'its Orca does not answer: {why.splitlines()[0][:160] if why else "no answer"}', state, now)


def down(machine: str) -> bool:
    """Down this tick: its Orca did not answer, or ssh could not reach it. Local never is."""
    if machine == 'local':
        return False
    return machine in _down or (machine in _cache and not _cache[machine][0])


def back_up(machine: str, state: Optional[Path]) -> None:
    """The machine answers again: its waiting-list line goes."""
    mark = _since(machine, state)
    if mark is not None:
        try:
            mark.unlink()
        except OSError:
            pass


def known_down(state: Optional[Path]) -> list:
    """The machines with a first-down time on record."""
    folder = Path(state) / 'unreachable' if state else None
    return sorted(p.name[:-len('.since')] for p in folder.glob('*.since')) if folder and folder.is_dir() else []


# ---- No way in (sf#767) ---------------------------------------------------------------------------------------------------------------
# A machine the Mac reaches with libexec/ssh-two-ways (brother-vm: Cloudflare, then Tailscale) has <state>/reach/<machine>.json, written
# by every ssh connection to it. The tick probes each such machine (one `ssh <machine> true`, which writes the record afresh); when no way
# has worked for over 5 minutes (owner, 7 Dec 2026, q6 = A) it is one line on the waiting list and in Needs you, gone when a way works.

UNREACHABLE_AFTER = 300


def ways_record(machine: str, state: Optional[Path]) -> dict:
    try:
        return json.loads((Path(state) / 'reach' / f'{machine}.json').read_text()) if state else {}
    except (OSError, ValueError):
        return {}


def watched(state: Optional[Path]) -> list:
    """The machines reached through ssh-two-ways: those with a record."""
    folder = Path(state) / 'reach' if state else None
    return sorted(p.stem for p in folder.glob('*.json') if not p.name.startswith('.')) if folder and folder.is_dir() else []


def no_way_in(state: Optional[Path], now: Optional[float] = None, after: int = UNREACHABLE_AFTER) -> list:
    """[{machine, since, tried}]: the watched machines no way has reached for `after` seconds or more, by their last records."""
    now = time.time() if now is None else now
    out = []
    for machine in watched(state):
        rec = ways_record(machine, state)
        if 'way' not in rec or rec['way'] is not None:
            continue
        since = float(rec.get('down_since') or rec.get('at') or now)
        if now - since >= after:
            out.append({'machine': machine, 'since': since, 'tried': [t.get('way', '') for t in rec.get('tried') or []]})
    return out


def outages(state: Optional[Path], now: Optional[float] = None, after_minutes: int = 30, tasks: Optional[dict] = None) -> list:
    """[{machine, since, tasks}]: the machines down this tick for `after_minutes` or more, for the owner's waiting list."""
    now = time.time() if now is None else now
    out = []
    for machine in known_down(state):
        if not down(machine):           # Orca or ssh: a tick whose probe ran first makes no Orca call there
            continue
        try:
            since = float(_since(machine, state).read_text())
        except (OSError, ValueError):
            continue
        if now - since >= after_minutes * 60:
            out.append({'machine': machine, 'since': since, 'tasks': (tasks or {}).get(machine, 0)})
    return out
