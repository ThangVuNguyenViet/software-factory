"""Joins of a conflict fix (sf#874, ADR 0045): where a PR's own change and a change main took since meet in a conflict, named with the main
PR on the other side, and whether the fix's new commits add or change a test. Read from git only, no model call."""
from __future__ import annotations

from dataclasses import dataclass
from typing import List


@dataclass(frozen=True)
class Join:
    path: str
    where: str
    main_side: str


def is_code(path: str) -> bool:
    return True


def before_merge(repo_dir: str, head: str, main_ref: str) -> List[Join]:
    return []


def of_merge(repo_dir: str, merge_sha: str) -> List[Join]:
    return []


def tests_changed(repo_dir: str, old_head: str, new_head: str) -> List[str]:
    return []
