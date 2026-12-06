"""Red evidence from git (owner, 6 Dec 2026)."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class Result:
    problems: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    slices: list = field(default_factory=list)
    no_test: list = field(default_factory=list)


def parse_body(body: str) -> Result:
    return Result()


def check(repo_dir: str, body: str, base: str, head: str) -> Result:
    return Result()
