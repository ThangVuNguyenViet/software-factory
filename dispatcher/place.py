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

from dispatcher import reach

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
    if task.machine:
        return task.machine if is_open(task.machine) else HOLD
    candidates = [m for m in readings if is_open(m)]       # readings keep the order of dispatcher.yaml
    if not candidates:
        return HOLD
    return max(candidates, key=lambda m: (readings[m].headroom, m == LOCAL, -candidates.index(m)))     # ties: the Mac, then the yaml order


def read(config, tasks, state=None) -> dict:
    """Capacity of every configured machine: its gate's answer and the workers open tasks already have there.
    A machine ssh cannot reach is not asked its gate and is not open; it is said once an hour (state = where the marker lives)."""
    out = {}
    for name, machine in config.machines.items():
        running = sum(1 for t in tasks for w in t.workers if w.machine == name and w.step == t.step)
        ok, why = reach.probe(name)
        if not ok:
            reach.say_once(name, why, state)
            out[name] = Capacity(False, running, machine.max_workers, f'HOLD target={name} unreachable: {why}', reachable=False)
            continue
        allowed, line = spill.ask_gate(machine.gate or spill.default_gate(), name)
        out[name] = Capacity(allowed, running, machine.max_workers, line)
    return out
