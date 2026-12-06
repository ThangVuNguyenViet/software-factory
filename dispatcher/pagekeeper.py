"""The page keeper (#700, ADR 0030): owner pages outlive their worker."""
from __future__ import annotations

from pathlib import Path


def keep(state: Path, config, waiting: list, open_tasks=None) -> list:
    return []    # STUB(#700): the keeper is built in the next commit
