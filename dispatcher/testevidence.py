"""The evidence a PR declares for its behaviour changes, gathered from git (owner, 6 Dec 2026). No model call.

Four kinds, chosen by the implementor and declared in the PR body: (a) a red-then-green test (dispatcher/redcheck.py checks the tests the PR
adds, from git), (b) a verification run, (c) a formal check, (d) a named exception ("No test: ..."). The static rules and the mutation run
on the changed lines are facts for the critic. Hard problems: a missing or failing red, no declared evidence, an assertion-free test."""
from __future__ import annotations

import json
from pathlib import Path

from . import mutation, redcheck, testrules


def gather(repo_dir: str, body: str, base: str, head: str, run=redcheck.sh) -> dict:
    red = redcheck.check(repo_dir, body, base, head, run=run)
    rules = testrules.scan(repo_dir, base, head)
    problems = list(red.problems)
    problems += [f'{f["file"]}:{f["line"]} assertion-free test ({f["text"]}): a test with no assertion proves nothing; assert the behaviour or delete it' for f in rules.hard]
    return {'problems': problems, 'red': red.slices, 'evidence': red.evidence, 'no_test': red.no_test, 'notes': red.notes,
            'rules': {'hard': rules.hard, 'flags': rules.flags}, 'mutation': mutation.run(repo_dir, base, head, run=run)}


def write(folder, facts: dict) -> None:
    """red.json is what the review page's Red panel reads; test-evidence.json is the whole record for the critic."""
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'red.json').write_text(json.dumps({'slices': facts.get('red', []), 'evidence': facts.get('evidence', []), 'no_test': facts.get('no_test', [])}, indent=2))
    (folder / 'test-evidence.json').write_text(json.dumps(facts, indent=2))
