"""Scope bleed (sf#873, ADR 0044): a PR whose diff against its base shows files outside its own change. STUB until the next commit."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Bleed:
    files: list = field(default_factory=list)
    foreign: list = field(default_factory=list)
    behind: int = 0
    base: str = ''

    def __bool__(self):
        return bool(self.files or self.foreign)

    def message(self) -> str:
        return ''


def own_commits(repo_dir, head, base_ref, main_ref):
    return []


def check(repo_dir, repo, pr, gh=None, default_branch='main'):
    return Bleed()
