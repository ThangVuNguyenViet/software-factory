"""Static rules on a PR's new or changed tests (owner, 6 Dec 2026, research classes 2, 5, 6, 9, 13, 16)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Findings:
    hard: list = field(default_factory=list)     # assertion-free tests: the PR goes back to its implementor
    flags: list = field(default_factory=list)    # judged by the critic: not blocks


def scan(repo_dir: str, base: str, head: str) -> Findings:
    return Findings()
