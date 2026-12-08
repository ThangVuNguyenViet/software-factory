"""Workers the AI account refused (sf#881, ADR 0043). Stub."""
from __future__ import annotations

from pathlib import Path
from typing import Optional


def note(state: Path, machine: str, dispatch: str, task: Optional[str] = None, now: Optional[float] = None) -> None:
    return None


def due(state: Path, now: Optional[float] = None, every_minutes: int = 15) -> list:
    return []


def resumed(state: Path, dispatch: str, now: Optional[float] = None) -> None:
    return None


def cleared(state: Path, dispatch: str) -> None:
    return None


def lines(state: Path, now: Optional[float] = None, after_minutes: int = 30) -> list:
    return []
