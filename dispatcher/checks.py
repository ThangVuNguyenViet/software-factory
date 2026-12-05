"""Code checks for what the primary thread hands the dispatcher (#597). Plain code, no model call.

A review page is the one `bin/ship review-page review` builds (its index.html carries the generator meta); a grill page's state has a
final round with the Approve spec question. A README that says "Review: none" is neither. "Review: none" means no critic, never no page."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

GENERATOR = '<meta name="generator" content="software-factory review/review-page.mjs">'


def page_index(page) -> Path:
    root = Path(page).expanduser()
    return root if root.suffix == '.html' else root / 'index.html'


def review_page_problem(page: Optional[str]) -> Optional[str]:
    """None when `page` is a folder (or index.html) built by bin/ship review-page; else what is wrong."""
    if not page:
        return ('a non-docs PR needs its review page: build it with bin/ship review-page review (the review-artifact skill) and pass '
                '--review-page <folder>. "Review: none" means no critic, never no page.')
    index = page_index(page)
    if not index.is_file():
        return f'{page} has no index.html; build the page with bin/ship review-page review and pass its folder'
    try:
        text = index.read_text(errors='replace')
    except OSError as err:
        return f'{index} cannot be read: {err}'
    if GENERATOR not in text:
        return f'{index} was not built by bin/ship review-page review (no generator mark); a README or a note is not the review page. "Review: none" means no critic, never no page.'
    return None


def _questions(state: dict) -> list:
    return [q for q in state.get('questions', []) if isinstance(q, dict)]


def _says_approve(q: dict) -> bool:
    texts = [q.get('title', ''), q.get('body', '')] + [o.get('text', '') for o in q.get('options', []) if isinstance(o, dict)]
    return any('approve spec' in str(t).lower() for t in texts)


def grill_page_problem(session: Optional[str]) -> Optional[str]:
    """None when the grill-with-ui session's state.json has a question that asks Approve spec in its last round."""
    if not session:
        return ('give the grill-with-ui session folder: grill-ready --session <folder>; its state needs a final round that asks '
                'Approve spec / Change / Hold (every task is grilled, a small one in one round, ADR 0013)')
    path = Path(session).expanduser() / 'state.json'
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        return f'{path} cannot be read as the grill state: {err}'
    questions = _questions(state)
    last = max((q.get('round') or 0 for q in questions), default=0)
    if not any(_says_approve(q) and (q.get('round') or 0) == last for q in questions):
        return (f'{path} has no final "Approve spec" round: add the last round (Approve spec / Change / Hold) before grill-ready; a small '
                'task is one round, and a task is never skipped (ADR 0013)')
    return None


def grill_open_problem(session: Optional[str]) -> Optional[str]:
    """None when the session has a round up for the owner. The page opens for him at round 1 (owner, 5 Dec 2026: a VM grill sat unseen,
    because grill-ready used to wait for the last round); the Approve spec round is checked when the grill is approved."""
    if not session:
        return 'give the grill-with-ui session folder: grill-ready --session <folder>'
    path = Path(session).expanduser() / 'state.json'
    try:
        state = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        return f'{path} cannot be read as the grill state: {err}'
    if not _questions(state):
        return f'{path} has no questions yet: put round 1 on the page, then run grill-ready'
    return None
