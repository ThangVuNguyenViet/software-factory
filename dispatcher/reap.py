"""proc-reap on every machine (sf#790): stub."""
from __future__ import annotations

from pathlib import Path


def holds(config, state: Path, tasks=None):
    return {'tasks': [], 'sessions': [], 'dispatches': []}


def run(config, state: Path, dry_run: bool = False, skip=(), tasks=None) -> dict:
    return {}
