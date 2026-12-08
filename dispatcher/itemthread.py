"""Text the owner types in a task's Needs-you item reaches the task's worker (owner, 7 Dec 2026, sf#818)."""
from __future__ import annotations


def relay(state, mail: str, tasks, deliver) -> dict:
    return {'handled': False, 'replies': []}
