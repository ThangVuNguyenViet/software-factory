"""Placement (ADR 0003, 0008): which machine starts a task's worker, as a pure function of the task and the capacity readings.

Pinned -> the Mac only. on:<machine> set -> that machine only. Otherwise the open machine with more headroom under its max_workers
(ties go to the Mac); a machine is open when its spawn gate allows and it runs fewer than max_workers. Nothing open -> hold: the
tick waits and the next tick (the next capacity event) tries again, so no state is kept for a held task.
The gate is read through libexec/spill.py (ask_gate), the same `ALLOW|HOLD target=...` rule the queue uses."""
from __future__ import annotations

import importlib.util
from dataclasses import dataclass
from pathlib import Path

LOCAL, VM, HOLD = 'local', 'brother-vm', 'hold'
MACHINES = (LOCAL, VM)

_spec = importlib.util.spec_from_file_location('spill', Path(__file__).resolve().parent.parent / 'libexec' / 'spill.py')
spill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(spill)


@dataclass(frozen=True)
class Capacity:
    allowed: bool        # the spawn gate said ALLOW
    running: int         # workers of open tasks on this machine
    max_workers: int
    line: str = ''       # the gate's own line, for the log

    @property
    def headroom(self) -> int:
        return self.max_workers - self.running

    @property
    def open(self) -> bool:
        return self.allowed and self.headroom > 0


def place(task, readings: dict) -> str:
    def is_open(machine):
        return machine in readings and readings[machine].open
    if task.pinned:
        return LOCAL if is_open(LOCAL) else HOLD
    if task.machine:
        return task.machine if is_open(task.machine) else HOLD
    candidates = [m for m in MACHINES if is_open(m)]
    if not candidates:
        return HOLD
    return max(candidates, key=lambda m: (readings[m].headroom, m == LOCAL))


def read(config, tasks) -> dict:
    """Capacity of every configured machine: its gate's answer and the workers open tasks already have there."""
    out = {}
    for name, machine in config.machines.items():
        running = sum(1 for t in tasks for w in t.workers if w.machine == name and w.step == t.step)
        allowed, line = spill.ask_gate(machine.gate or spill.default_gate(), name)
        out[name] = Capacity(allowed, running, machine.max_workers, line)
    return out
