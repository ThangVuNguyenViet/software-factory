"""Owner feedback becomes memory (owner, 5 Dec 2026, from Sydney Runkle's "Proactive Agent Engineering"). Every owner note is kept, as it
comes, in <state>/feedback.jsonl: the review page's Send back and Hold notes and thread comments, the prototype gate's Change notes and
every ask page answer with text. Plain code; no model call.

A nightly Orca automation ("GOD dream", Sonnet) reads the notes since its last run and ingests the ones that would apply to the next task
too into GOD's wiki (the repo's page, owner-preferences.md), dated and citing the issue or PR; one-off corrections stay on the task.
Its precheck is `bin/dispatch dream --pending`, which exits 0 only when there is new feedback, so a quiet night costs no tokens.
Before a design session, implementor or retro brief is written, code adds the repo's wiki page and the preferences page as pointers."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import List, Optional

PREFERENCES = 'owner-preferences'


def _file(state) -> Path:
    return Path(state) / 'feedback.jsonl'


def _stamp(state) -> Path:
    return Path(state) / 'dream.stamp'


def record(state, source: str, text: str, task: Optional[str] = None, repo: Optional[str] = None, now: Optional[float] = None) -> bool:
    """Keep one owner note. Empty text, and the dispatcher's own words ("Answered elsewhere"), are not feedback."""
    text = (text or '').strip()
    if not text or text in ('Answered elsewhere',):
        return False
    repo = repo or (task.split('#', 1)[0] if task and '#' in task else None)
    row = {'at': now or time.time(), 'source': source, 'task': task, 'repo': repo, 'text': text[:4000]}
    path = _file(state)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as out:
        out.write(json.dumps(row) + '\n')
    return True


def since(state, after: float) -> List[dict]:
    try:
        rows = [json.loads(l) for l in _file(state).read_text().splitlines() if l.strip()]
    except (OSError, ValueError):
        return []
    return [r for r in rows if float(r.get('at') or 0) > after]


def last_dream(state) -> float:
    try:
        return float(_stamp(state).read_text().split()[0])
    except (OSError, ValueError, IndexError):
        return 0.0


def pending(state) -> List[dict]:
    return since(state, last_dream(state))


def mark_dreamt(state, now: Optional[float] = None) -> None:
    _stamp(state).write_text(f'{now or time.time()}\n')


def wiki_dir() -> Path:
    return Path(os.environ.get('GOD_WIKI') or '~/.orca/bots/god/wiki').expanduser()


def page_for(repo: str) -> str:
    return repo.split('/')[-1].lower()


def pointers(repo: str, wiki: Optional[Path] = None) -> str:
    """The brief's memory pointers: the repo's wiki page and the owner's preferences, when they exist."""
    wiki = wiki or wiki_dir()
    found = [wiki / f'{name}.md' for name in (page_for(repo), PREFERENCES) if (wiki / f'{name}.md').exists()]
    if not found:
        return ''
    return ('What the owner taught on earlier tasks (GOD\'s wiki; the newest claim wins, a superseded one is history): '
            + ', '.join(str(p) for p in found) + '. Read them before you start.\n')


ROOT = Path(__file__).resolve().parent.parent


def dream_brief(state) -> str:
    """The nightly session's prompt: the notes since the last run and how to ingest them. Kept short; the model judges what generalises."""
    rows = pending(state)
    notes = '\n'.join(f'- {time.strftime("%Y-%m-%d", time.localtime(r["at"]))} {r.get("task") or r.get("repo") or "no task"} '
                      f'({r["source"]}): {r["text"]}' for r in rows) or '- none'
    return ('You are GOD\'s nightly dream: turn the owner\'s feedback into memory. Be sparing: a note enters the wiki only when it would '
            'apply to the next task too (a rule, a preference, a recurring correction); a one-off correction of one task stays on that '
            'task. Before adding, read the page and skip a claim the wiki already holds; when a note changes an older claim, add the '
            'new one with --supersedes.\n'
            f'Pages: the repo\'s page (<repo name>.md, e.g. carehub.md) for project rules, {PREFERENCES}.md for how the owner works '
            'everywhere. Add each claim with\n'
            f'`{ROOT}/libexec/god-wiki add <page> "<claim> (<repo>#<issue> or PR #n)" --date <the note\'s date>`\n'
            'A correction the owner made more than once about product code (the same mistake class in two tasks) is not a wiki claim: '
            'file it with `{root}/bin/dispatch file-change "<the mistake class, where it happened, the check that stops it>" --repo <repo> '
            '--from dream`, naming the highest level that stops it (architecture, types, a lint or CI rule, a test, docs last) per the '
            '`correct` skill (~/.agents/skills/correct/SKILL.md).\n'.replace('{root}', str(ROOT)) +
            f'Then run `{ROOT}/bin/dispatch dream --done` so these notes are not read again, and end. Open no PR, start no helpers.\n\n'
            f'Feedback since the last run:\n{notes}\n')
