"""Earned autonomy (owner, 5 Dec 2026). Code keeps a trust record per repo and kind of change, the kind read from the PR's files. A merge
with no Send back and a good outcome (dispatcher/outcome.py) counts; a Send back or a bad outcome sets that kind back to 0 and revokes a
skip. At 10 clean merges in a row the dispatcher asks once, on an ask page with the record: skip the review page for that kind? Only
the owner's "Skip it" turns it on. A skipped kind merges after CI and a passing critic decision, and each such merge stays on the waiting
list for a day as "merged without review" with Revert. Never skipped: UI, the critic size guide's risky paths, auth, payments, migrations,
infra. Kept in <state>/trust.json; no model call."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Dict, Iterable, List, Optional

OFFER_AT = 10
AGAIN_AT = 20
KINDS = ('tests-only', 'copy-only', 'config', 'deps-bump', 'UI', 'backend')
NEVER = ('UI', 'risky')
SENSITIVE = re.compile(r'(^|/)(auth|oauth|payments?|billing|migrations?|infra|terraform|k8s)(/|\.|_|-|$)', re.I)
TEST = re.compile(r'(^|/)(tests?|__tests__|spec|integration_test)/|[._-](test|spec)\.[a-z]+$|_test\.(py|go|dart)$', re.I)
COPY = re.compile(r'\.md$|(^|/)(i18n|l10n|locales?|translations?)/|\.(arb|po|pot|xliff|strings)$', re.I)
DEPS = re.compile(r'(^|/)(package\.json|pnpm-lock\.yaml|package-lock\.json|yarn\.lock|pubspec\.(yaml|lock)|requirements[^/]*\.txt|'
                  r'poetry\.lock|pyproject\.toml|go\.(mod|sum)|Cargo\.(toml|lock)|Gemfile(\.lock)?|uv\.lock)$')
CONFIG = re.compile(r'\.(ya?ml|toml|ini|cfg|conf|json|env\.example)$|(^|/)\.[a-z]+rc$', re.I)


def kind_of(files: Iterable[str], ui_files: Iterable[str], risky: bool) -> str:
    files = [f for f in files if f]
    if risky or any(SENSITIVE.search(f) for f in files):
        return 'risky'
    if list(ui_files):
        return 'UI'
    if files and all(TEST.search(f) for f in files):
        return 'tests-only'
    if files and all(COPY.search(f) for f in files):
        return 'copy-only'
    if files and all(DEPS.search(f) for f in files):
        return 'deps-bump'
    if files and all(CONFIG.search(f) and not DEPS.search(f) for f in files):
        return 'config'
    return 'backend'


def _file(state) -> Path:
    return Path(state) / 'trust.json'


def load(state) -> Dict[str, Dict[str, dict]]:
    try:
        return json.loads(_file(state).read_text())
    except (OSError, ValueError):
        return {}


def _locked(state):
    """trust.json under its lock, written by rename: housekeeping counts verdicts while a tick handles the owner's answer (ADR 0036)."""
    from .gate import locked_json
    return locked_json(_file(state))


def row(data, repo: str, kind: str) -> dict:
    return data.setdefault(repo, {}).setdefault(kind, {'clean': 0, 'skip': False, 'offer_at': OFFER_AT, 'offered': False, 'history': []})


def count(state, repo: str, kind: str, good: bool, task_id: str, why: str = '', now: Optional[float] = None) -> dict:
    """One finished merge's verdict: clean (no Send back, good outcome) or not. Not clean resets the count and revokes a skip."""
    with _locked(state) as data:
        r = row(data, repo, kind)
        if good:
            r['clean'] += 1
        else:
            r['clean'], r['skip'], r['offered'] = 0, False, False
            r['offer_at'] = OFFER_AT
        r['history'] = (r['history'] + [{'task': task_id, 'good': good, 'why': why, 'at': now or time.time()}])[-30:]
    return r


def offers(state) -> List[tuple]:
    """(repo, kind, row) whose clean run reached its offer and was not offered yet. UI and risky kinds are never offered."""
    return [(repo, kind, r) for repo, kinds in load(state).items() for kind, r in kinds.items()
            if kind not in NEVER and not r['skip'] and not r['offered'] and r['clean'] >= r['offer_at']]


def mark_offered(state, repo: str, kind: str) -> None:
    with _locked(state) as data:
        row(data, repo, kind)['offered'] = True


def answer(state, repo: str, kind: str, label: str) -> None:
    """The owner's answer on the offer: Skip it / Keep reviewing / Ask again after 20."""
    with _locked(state) as data:
        r = row(data, repo, kind)
        if label.startswith('Skip'):
            r['skip'] = True
        elif label.startswith('Ask again'):
            r['offered'], r['offer_at'] = False, r['clean'] + AGAIN_AT - OFFER_AT if r['clean'] >= OFFER_AT else AGAIN_AT


def skips(state, repo: str, kind: str) -> bool:
    return kind not in NEVER and bool(load(state).get(repo, {}).get(kind, {}).get('skip'))


def offer_question(repo: str, kind: str) -> str:
    return f'Skip the review page for {repo} {kind} PRs and merge after CI?'


def offer_context(repo: str, kind: str, r: dict) -> str:
    lines = '\n'.join(f'- {time.strftime("%Y-%m-%d", time.localtime(h["at"]))} {h["task"]}: {"clean" if h["good"] else "not clean: " + h["why"]}'
                      for h in r['history'][-r['clean']:])
    return (f'The last {r["clean"]} {kind} PRs in {repo} merged with no Send back and a good outcome after a day and a week '
            f'(CI on main, no revert, no later fix). With Skip it, a {kind} PR merges after CI and a passing critic decision; each one '
            f'stays on the waiting list for a day as "merged without review" with Revert, and any bad outcome sets the kind back to review.'
            f'\n\nThe record:\n{lines}')


OPTIONS = ['Skip it (recommended) | the next ' + '{kind} PRs merge after CI; each is listed for a day with Revert',
           'Keep reviewing | every {kind} PR keeps its review page and your Merge',
           'Ask again after 20 | asked again at 20 clean merges in a row']
