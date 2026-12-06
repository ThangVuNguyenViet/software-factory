"""What every `ship gate` still keeps from the machine's old gate queue: a refusal to start on a full disk (resource protection).

The queue itself (tickets, memory-sized slots, backfill) is gone (owner, 2026-11-21, sf#344); the one-gate-per-worktree lock was retired
in the rule audit (owner, 6 Dec 2026).

Settings: SHIP_GATE_MIN_FREE_GIB (6).
"""

import os
import shutil


def min_free_gib():
    """The free space a gate needs to start. 13 Nov 2026: a gate failed with ENOSPC in ~/.dsh/state with 4.1 GiB free."""
    return float(os.environ.get('SHIP_GATE_MIN_FREE_GIB', '6'))


class DiskTooFull(Exception):
    pass


def require_free_disk(paths=None):
    """Raises DiskTooFull when the disk under the gate's state or the checkout has less than min_free_gib() free."""
    floor = min_free_gib()
    for where in dict.fromkeys(str(p) for p in (paths or [])):
        try:
            usage = shutil.disk_usage(where)
        except OSError:
            continue
        free = usage.free / 1024**3
        if free < floor:
            raise DiskTooFull(
                f'only {free:.1f} GiB is free on the disk holding {where}; a gate needs {floor:.0f} GiB, so it did not start. '
                'Free space, then run it again.'
            )
