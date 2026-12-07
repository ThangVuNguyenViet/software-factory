"""Placement (ADR 0003, 0008): which machine starts a task's worker, as a pure function of the task and the capacity readings.

Pinned -> the Mac only. on:<machine> set -> that machine only. Otherwise the open machine with the most headroom (ties go to the Mac);
a machine is open when its spawn gate allows (RAM, CPU, disk). There is no worker-count cap (owner, 3 Dec and 6 Dec 2026): max_workers
is unset, and headroom is then the fewest running workers; a number in dispatcher.yaml is still honoured as a cap. Nothing open -> hold: the
tick waits and the next tick (the next capacity event) tries again, so no state is kept for a held task.
The gate is read through libexec/spill.py (ask_gate), the same `ALLOW|HOLD target=...` rule the queue uses."""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from dispatcher import dryrun, reach, wtcap

NO_CAP = 10_000     # headroom when a machine has no max_workers: placement then prefers the machine running fewer workers
LOCAL, HOLD = 'local', 'hold'     # any number of machines: the others are whatever dispatcher.yaml lists (brother-vm, my-pc, ...)

_spec = importlib.util.spec_from_file_location('spill', Path(__file__).resolve().parent.parent / 'libexec' / 'spill.py')
spill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spill)


@dataclass(frozen=True)
class Capacity:
    allowed: bool        # the spawn gate said ALLOW
    running: int         # workers of open tasks on this machine
    max_workers: Optional[int]     # None: no cap, only the spawn gate (owner, 6 Dec 2026)
    line: str = ''       # the gate's own line, for the log
    reachable: bool = True   # ssh answered; an unreachable machine is skipped, never an error

    @property
    def headroom(self) -> int:
        return (NO_CAP if self.max_workers is None else self.max_workers) - self.running

    @property
    def open(self) -> bool:
        return self.reachable and self.allowed and self.headroom > 0


def place(task, readings: dict) -> str:
    def is_open(machine):
        return machine in readings and readings[machine].open
    if task.pinned:
        return LOCAL if is_open(LOCAL) else HOLD
    if task.machine in readings:      # a machine that left dispatcher.yaml (ADR 0046: the Mac only) is not kept: the task moves
        return task.machine if is_open(task.machine) else HOLD
    candidates = [m for m in readings if is_open(m)]       # readings keep the order of dispatcher.yaml
    if not candidates:
        return HOLD
    return max(candidates, key=lambda m: (readings[m].headroom, m == LOCAL, -candidates.index(m)))     # ties: the Mac, then the yaml order


STARTING_SECONDS = 300   # a worker this young has not reached its memory yet (owner, 6 Dec 2026: one tick started many before RAM rose)
STARTING_GB = 1.5        # what one starting worker is counted as on the Mac (mem_used)
STARTING_PCT = 5         # and on a Linux machine (mem_free %)


def _starts_file(state) -> Optional[Path]:
    return Path(state) / 'state' / 'starts.json' if state else None


def note_start(state, machine: str, now: Optional[float] = None) -> None:
    """A worker just started on `machine`: counted against its gate until STARTING_SECONDS pass."""
    import json
    import time
    f = _starts_file(state)
    if f is None:
        return
    now = now or time.time()
    rows = [r for r in starting_rows(state, now)] + [[machine, now]]
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rows))


def starting_rows(state, now: Optional[float] = None) -> list:
    import json
    import time
    f = _starts_file(state)
    now = now or time.time()
    try:
        return [r for r in json.loads(f.read_text()) if now - float(r[1]) < STARTING_SECONDS]
    except (OSError, ValueError, TypeError, AttributeError, IndexError):
        return []


def with_starting(allowed: bool, line: str, starting: int):
    """The gate's answer once the workers still starting are counted: their memory is not in the reading yet."""
    import re
    if not allowed or not starting:
        return allowed, line
    m = re.search(r'mem_used=([\d.]+)GB \(max ([\d.]+)GB\)', line)
    if m and float(m.group(1)) + starting * STARTING_GB > float(m.group(2)):
        return False, f'HOLD {line} + {starting} starting'
    m = re.search(r'mem_free=([\d.]+)% \(min ([\d.]+)%\)', line)
    if m and float(m.group(1)) - starting * STARTING_PCT < float(m.group(2)):
        return False, f'HOLD {line} - {starting} starting'
    return allowed, line


def read(config, tasks, state=None) -> dict:
    """Capacity of every configured machine: its gate's answer and the workers open tasks already have there.
    A machine ssh cannot reach is not asked its gate and is not open; it is said once an hour (state = where the marker lives).
    A machine the gate holds for disk is cleaned at once and asked again (dispatcher/wtcap.py#clean_on_disk_hold, sf#827)."""
    out = {}
    for name, machine in config.machines.items():
        running = sum(1 for t in tasks for w in t.workers if w.machine == name and w.step == t.step)
        ok, why = reach.probe(name)
        if not ok:
            reach.say_once(name, why, state)
            out[name] = Capacity(False, running, machine.max_workers, f'HOLD target={name} unreachable: {why}', reachable=False)
            continue
        gate = machine.gate or spill.default_gate()
        allowed, line = spill.ask_gate(gate, name)
        if wtcap.disk_held(allowed, line):     # sf#827: clean that machine at once and ask again, once per tick
            allowed, line = wtcap.clean_on_disk_hold(config, state, name, lambda: spill.ask_gate(gate, name), line,
                                                     dryrun.active())
        allowed, line = with_starting(allowed, line, sum(1 for r in starting_rows(state) if r[0] == name))
        out[name] = Capacity(allowed, running, machine.max_workers, line)
    return out
