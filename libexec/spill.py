#!/usr/bin/env python3
"""Where a held Mac job runs: the spill rule (owner, 2026-12-04: "let a Mac job spill to the VM when the Mac holds").

GOD's queue starts each job on a target, `local` (the Mac) or `brother-vm`, after its spawn gate (`libexec/spawn-gate.sh <target>`, which
prints `ALLOW target=...` and exits 0, or `HOLD target=...` and exits non-zero). The rule for a job asked for `local`:

1. the gate allows `local`: it runs on the Mac;
2. the gate holds `local` and allows `brother-vm`: it spills to the VM;
3. the gate holds both: it waits on the Mac's gate, as before.

A job asked for `brother-vm` only asks the VM's gate, and a pinned job (`--pin`, one that needs the Mac itself: a simulator, a
signed build, the owner's browser) never spills. A gate that cannot be run counts as a hold.

This is the rule and its test only. GOD's queue (`~/.orca/bots/god/bin/queue.mjs`, from god/worker/queue.mjs since sf#697) still has to call it, or do the
same, before it holds a `local` start.

    python3 libexec/spill.py [--target local|brother-vm] [--pin] [--gate PATH] [--json]

It prints the placement (`local`, `brother-vm` or `hold`) and each gate line it read; exit 0 when the job may start, 1 on hold.
"""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

LOCAL, VM, HOLD = 'local', 'brother-vm', 'hold'


def default_gate():
    """The spawn gate: $GOD_SPAWN_GATE, else this checkout's libexec/spawn-gate.sh (sf#790: it was GOD's home copy, outside git, so a
    fix to it never reached the Mac)."""
    return os.environ.get('GOD_SPAWN_GATE') or str(Path(__file__).resolve().parent / 'spawn-gate.sh')


def ask_gate(gate, target):
    """(allowed, line) for one target: the gate's first output line, or why it could not run."""
    try:
        done = subprocess.run(['sh', gate, target], capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f'HOLD target={target} gate did not run: {error}'
    line = (done.stdout.strip().splitlines() or [done.stderr.strip() or f'exit {done.returncode}'])[0]
    return done.returncode == 0, line


def place(target=LOCAL, pin=False, gate=None, spill_to=(VM,)):
    """Where the job starts, and the gate lines read: (LOCAL | VM | HOLD, [line, ...])."""
    gate = gate or default_gate()
    allowed, line = ask_gate(gate, target)
    lines = [line]
    if allowed:
        return target, lines
    if target != LOCAL or pin:
        return HOLD, lines
    for other in spill_to:      # any number of machines: the first whose gate allows
        allowed, line = ask_gate(gate, other)
        lines.append(line)
        if allowed:
            return other, lines
    return HOLD, lines


def main(argv=None):
    p = argparse.ArgumentParser(description='Place a job: the Mac, the VM when the Mac holds, or hold.')
    p.add_argument('--target', default=LOCAL, help='the machine the job asked for (default local): local or a machine in dispatcher.yaml')
    p.add_argument('--spill-to', default=VM, help='comma-separated machines a held local job may spill to, in order (default brother-vm)')
    p.add_argument('--pin', action='store_true', help='the job needs this machine: never spill')
    p.add_argument('--gate', help='spawn gate script (default $GOD_SPAWN_GATE or libexec/spawn-gate.sh)')
    p.add_argument('--json', action='store_true')
    a = p.parse_args(argv)
    where, lines = place(a.target, a.pin, a.gate, tuple(m for m in a.spill_to.split(',') if m))
    if a.json:
        print(json.dumps({'placement': where, 'asked': a.target, 'pinned': a.pin, 'gate': lines}))
    else:
        print(where)
        for line in lines:
            print(f'  {line}')
    return 1 if where == HOLD else 0


if __name__ == '__main__':
    sys.exit(main())
