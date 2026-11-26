"""Who answered a card, read from Pane's own approvals table (sf#412).

    answered(paths=None) -> [row] | None    every answered card in Pane's sessions.db: {id, qn, by, title, answer, text, pane, report,
                                            at}; None when no database could be read
    latest(rows, title=, pane=, pr=, since_ms=)  the newest row that matches
    about(row, repo, pr)                    whether the card is about repo#pr (its PR link, `<name>#<n>`, or its report's pr and repo)
    names_head(row, head) -> sha | ''       the sha the card names that `head` starts with
    is_merge(row)                           whether the answer is a Merge

Pane 2.4.253 tells the caller of `runpane notify` only the answer, and a profile run's history says `by: you` for every card,
Autopilot's included; only the approvals row says who answered: `answered_by` is 'autopilot' for `runpane autopilot answer`,
'you' (or empty, which `runpane inbox` also reads as the person) for the person. Rows in the Undo hold (state 'sent') are not
answers yet. The table is read with sqlite3 in read-only mode; nothing here writes to Pane.

PANE_SESSIONS_DB names the database (several joined with the path separator; the tests use their own); else PANE_DIR's, else
~/.pane's and ~/.pane_remote's (a Linux machine's headless daemon). Parses on Python 3.9.
"""

import json
import os
import re
import sqlite3
from pathlib import Path

PERSON = 'you'
SHA = re.compile(r'\b[0-9a-f]{7,40}\b')
COLUMNS = 'id, pane_id, qn, state, item_json, report_json, answered_by, created_at, ended_at'


def db_paths(env=None):
    env = os.environ if env is None else env
    if env.get('PANE_SESSIONS_DB'):
        return [Path(p) for p in env['PANE_SESSIONS_DB'].split(os.pathsep) if p]
    found = [Path(env['PANE_DIR']) / 'sessions.db'] if env.get('PANE_DIR') else []
    found += [Path.home() / '.pane' / 'sessions.db', Path.home() / '.pane_remote' / 'sessions.db']
    unique = []
    for path in found:
        if path not in unique:
            unique.append(path)
    return unique


def _rows(path):
    if not Path(path).is_file():
        return None
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True, timeout=5)
    except sqlite3.Error:
        return None
    try:
        return db.execute(f"SELECT {COLUMNS} FROM approvals WHERE state = 'answered'").fetchall()
    except sqlite3.Error:
        return None
    finally:
        db.close()


def _json(text):
    try:
        found = json.loads(text) if text else {}
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def flatten(value):
    """Every string in a JSON value, joined, so a link, a choice label or a report field can be searched as text."""
    if isinstance(value, dict):
        return ' '.join(flatten(v) for v in value.values())
    if isinstance(value, list):
        return ' '.join(flatten(v) for v in value)
    return str(value) if isinstance(value, (str, int)) and not isinstance(value, bool) else ''


def shape(raw):
    id_, pane, qn, _state, item_json, report_json, by, created, ended = raw
    item, report = _json(item_json), _json(report_json)
    title = str(item.get('title') or report.get('question') or '')
    shown = {k: item.get(k) for k in ('title', 'context', 'links', 'choices', 'questions')}
    return {'id': id_, 'qn': qn, 'by': by or PERSON, 'title': title, 'answer': str(item.get('answerSummary') or ''),
            'text': f'{flatten(shown)} {flatten(report)}', 'pane': pane, 'report': report, 'at': ended or created or 0}  # fmt: skip


def answered(paths=None):
    """Every answered card in Pane's approvals tables; None when none of them could be read."""
    rows, read = [], False
    for path in db_paths() if paths is None else paths:
        found = _rows(path)
        if found is None:
            continue
        read = True
        rows += [shape(raw) for raw in found]
    return rows if read else None


def about(row, repo, pr):
    """Whether the card is about repo#pr: its PR link, the repository's name next to #pr, or its report's pr in that repository."""
    name = re.escape(repo.split('/')[-1])
    text = row.get('text') or ''
    if re.search(rf'github\.com/{re.escape(repo)}/pull/{pr}\b', text, re.IGNORECASE):
        return True
    if re.search(rf'\b{name}\b[^#\n]{{0,16}}#{pr}\b', text, re.IGNORECASE):
        return True
    report = row.get('report') or {}
    named = str(report.get('repo') or report.get('prUrl') or report.get('url') or '')
    return str(report.get('pr') or '') == str(pr) and repo.lower() in named.lower()


def names_head(row, head):
    """The sha the card names (in its title, words, choices, links or report) that `head` starts with, else ''."""
    for sha in SHA.findall(row.get('text') or ''):
        if head.startswith(sha):
            return sha
    return ''


def shas(row):
    return SHA.findall(row.get('text') or '')


def is_merge(row):
    return bool(re.match(r'\s*merge\b', row.get('answer') or '', re.IGNORECASE))


def latest(rows, title=None, pane=None, pr=None, since_ms=None):
    """The newest answered card whose title starts with `title`, asked from Pane `pane`, linking pull/`pr`, answered at or after
    `since_ms`; None when there is none."""
    found = [
        row
        for row in rows or []
        if (title is None or row['title'].startswith(title))
        and (pane is None or row.get('pane') == pane)
        and (pr is None or re.search(rf'/pull/{pr}\b', row.get('text') or ''))
        and (since_ms is None or (row.get('at') or 0) >= since_ms)
    ]
    return max(found, key=lambda row: row.get('at') or 0) if found else None
