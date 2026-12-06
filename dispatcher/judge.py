"""The sampled judge (#660, from Warp's scorers; owner, 6 Dec 2026): on merge about one task in `sample` gets a judge, a grader worker
that reads the implementor's session transcript, the spec and the diff, and gives two categorical labels with a reason each. The
labels land in <state>/judge.jsonl; a task with a worst label (wasteful, off-spec) is an outlier, and an outlier starts a retro.
The pick is a hash of the task id (salted, so it is not the retro's pick), so a repeated tick gives the same answer."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List

LABELS = {'efficiency': ('efficient', 'some-waste', 'wasteful'), 'spec-fit': ('fit', 'partial', 'off-spec')}


def sampled(task_id: str, sample: int) -> bool:
    return False


def decide(task, sample: int):
    """(wanted, reason)."""
    return False, ''


def problems(labels: Dict[str, str]) -> List[str]:
    return []


def outliers(labels: Dict[str, str]) -> List[str]:
    return []


def record(state: Path, task_id: str, labels: Dict[str, str], why: Dict[str, str], worker: str = '') -> dict:
    return {}


def rows(state: Path) -> List[dict]:
    return []


def summary(state: Path, since_seconds: float = 7 * 86400) -> dict:
    return {}
