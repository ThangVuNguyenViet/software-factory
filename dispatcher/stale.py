"""sf#893 (carehub#1290 T7, owner q8 "accept A"): a PR left 2 days is brought up to date with main by its implementor, or closed by
the loop with a note. Plain code, no model call."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass(frozen=True)
class Rule:
    repos: Tuple[str, ...] = ()     # the repos it runs on (CareHub is the pilot, dispatcher.yaml stale_pr)
    days: float = 2                 # a PR whose head is this old gets the implementor's handoff
    close_after_days: float = 1     # the same head this long after the handoff is closed

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> 'Rule':
        data = data or {}
        return cls(repos=tuple(data.get('repos') or ()), days=float(data.get('days', 2)),
                   close_after_days=float(data.get('close_after_days', 1)))


def plan(prs, tasks, now: float, rule: Rule, closed_task=None) -> list:
    return []      # STUB(sf#893): the build fills this in
