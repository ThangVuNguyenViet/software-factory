"""A critic's Should-Fix list becomes issues (#664, folded into #661). Plain code, no model call.

The critic's findings reach only the implementor (its review-manifest.json, or the pi-subagents reviewer's report), so the implementor
records the Should-Fix list on the task's issue with `dispatch should-fix` (a marked comment, readable on every machine). When the PR
merges, the dispatcher files each one as an issue in the task's repo with its P0-P3 label, linked to the PR and the task. The list is
keyed by its sha: the same list recorded twice is one comment, and the filing records its progress in the task's artifacts
(`should-fix-filed`: <sha>:<count>). Filing runs once, right after the merge closes the task: when GitHub fails half-way, the issue
keeps the list and the count of what was filed, and the rest is not filed again by itself."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Optional

MARK = '<!-- dispatch:should-fix '
PRIORITIES = ('P0', 'P1', 'P2', 'P3')
DONE_KEY = 'should-fix-filed'


class Refused(ValueError):
    pass


def item(priority: str, what: str, where: str = '') -> dict:
    priority = (priority or '').strip().upper()
    if priority not in PRIORITIES:
        raise Refused(f'a Should-Fix priority is P0 to P3, not {priority or "empty"!r}')
    if not (what or '').strip():
        raise Refused('a Should-Fix needs what to fix')
    return {'priority': priority, 'what': ' '.join(what.split()), 'where': (where or '').strip()}


def parse_item(text: str) -> dict:
    """`--item "P2 | <what> | <where>"`."""
    parts = [p.strip() for p in text.split('|')]
    return item(parts[0], parts[1] if len(parts) > 1 else '', ' | '.join(parts[2:]))


def from_manifest(path) -> list:
    """The shouldFix list of a review-manifest.json (or the approval review-gate.mjs wrote from it): where, what, priority."""
    with open(path) as f:
        data = json.load(f)
    return [item(x.get('priority', ''), x.get('what', ''), x.get('where', '')) for x in data.get('shouldFix') or []]


def must_fix_count(path) -> int:
    """How many Must-Fix the critic's review-manifest.json names (its mustFix list)."""
    with open(path) as f:
        return len(json.load(f).get('mustFix') or [])


def digest(items: list) -> str:
    return hashlib.sha256(json.dumps(items, sort_keys=True).encode()).hexdigest()[:16]


def comment(pr: str, head: Optional[str], items: list, must_fix: int = 0) -> str:
    data = json.dumps({'sha': digest(items), 'pr': str(pr), 'head': head, 'items': items, 'must_fix': must_fix}).replace('--', '-\\u002d')
    lines = [f'- {x["priority"]}' + (f' `{x["where"]}`' if x['where'] else '') + f': {x["what"]}' for x in items]
    return (f'{MARK}{data} -->\nShould-Fix from the critic on PR #{pr}' + (f' (head {head[:8]})' if head else '') +
            ', filed as issues by the dispatcher after the merge:\n' + '\n'.join(lines))


def parse_all(comments) -> list:
    """Every recorded list on the issue, oldest first."""
    out = []
    for c in comments or []:
        body = c.get('body') or ''
        if body.startswith(MARK):
            try:
                out.append(json.loads(body[len(MARK):body.index(' -->')]))
            except ValueError:
                continue
    return out


def parse(comments) -> Optional[dict]:
    """The newest recorded list on the issue, else None."""
    got = parse_all(comments)
    return got[-1] if got else None


def title(x: dict) -> str:
    first = re.split(r'(?<=[^.\s][.!?])\s', x['what'], maxsplit=1)[0].rstrip('.!? ')
    if len(first) > 100:
        first = first[:99].rsplit(' ', 1)[0] + '…'
    return f'{first} ({x["priority"]})'


def body(task, recorded: dict, x: dict) -> str:
    head = recorded.get('head')
    return (f'Should-Fix {x["priority"]} from the independent critic on PR #{recorded["pr"]}' + (f' (head {head[:8]})' if head else '') +
            f' of {task.id}, filed by the dispatcher after the merge.\n\n' + (f'Where: `{x["where"]}`\n\n' if x['where'] else '') +
            f'{x["what"]}\n\nFrom: {task.id}.\n')


def record(task, pr: str, head: Optional[str], items: list, must_fix: int = 0) -> bool:
    """Put the list, and the critic's Must-Fix count (the retro's friction, sf#918), on the task's issue. False when the same list and
    count are already there."""
    from . import ledger
    got = task.should_fix
    if got and got.get('sha') == digest(items) and int(got.get('must_fix') or 0) == must_fix:
        return False
    ledger.gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', comment(pr, head, items, must_fix))
    return True


def file_all(task) -> list:
    """After the merge: file every recorded Should-Fix not filed yet; returns the new issue urls."""
    from . import ledger
    got = task.should_fix
    if not got or not got.get('items'):
        return []
    sha, _, done = str(task.artifacts.get(DONE_KEY) or '').partition(':')
    count = int(done) if sha == got['sha'] and done.isdigit() else 0
    urls = []
    for i, x in enumerate(got['items'][count:], start=count):
        ledger.ensure_label(task.repo, x['priority'])
        out = ledger.gh('issue', 'create', '-R', task.repo, '--title', title(x), '--body', body(task, got, x), '--label', x['priority'])
        urls.append(out.strip().splitlines()[-1] if out.strip() else '')
        task = ledger.record_artifacts(task, {DONE_KEY: f'{got["sha"]}:{i + 1}'})
    return urls
