"""Replay benchmarks (#661). Stub."""
from __future__ import annotations


def freeze(state, suite, repos, done_tasks=()) -> int:
    suite.touch()
    return 0


def run(state, suite, factory, ref, ask) -> dict:
    return {'sha': None, 'right': 0, 'cases': 0, 'kinds': {}, 'answers': {}}


def compare(state, suite, factory, base, head, ask) -> dict:
    return {'base': {'sha': None, 'right': 0}, 'head': {'sha': None, 'right': 0}, 'cases': 0, 'regressions': [], 'fixed': []}
