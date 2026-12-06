"""The factory's metrics (#652; owner, 6 Dec 2026, round 2). Facts only, from the issue (GitHub), the dispatcher's wake-up log and the
sessions' own logs; plain code, no model call. Stub: the tests come first."""
from __future__ import annotations

from collections import defaultdict


def task_facts(issue: dict, gates: dict, starts=(), now: float = 0.0) -> dict:
    return {'id': '', 'repo': issue.get('repo', ''), 'steps': [], 'sessions': {}, 'merged': 0.0, 'send_backs': 0, 'changes': 0, 'usd': 0.0}


def repo_table(facts: list, since: float, until: float) -> dict:
    return {f['repo']: {'merged': 0, 'autonomy': 0.0, 'steps': defaultdict(dict), 'cycle': {}, 'cost': {}, 'flow_efficiency': 0.0,
                        'flow_efficiency_no_owner': 0.0, 'first_time_right': {}} for f in facts}


def biggest(facts: list, n: int = 3) -> list:
    return []


def spend_line(session_file, machine: str) -> str:
    return ''


def parse_spend(text: str) -> list:
    return []
