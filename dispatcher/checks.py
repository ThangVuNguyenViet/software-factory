"""Code checks for what the primary thread hands the dispatcher (#597). Plain code, no model call.

A review page is the one `bin/ship review-page review` builds (its index.html carries the generator meta); a grill page's state has a
final round with the Approve spec question. A README that says "Review: none" is neither. "Review: none" means no critic, never no page."""
from __future__ import annotations

import json
import re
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
    """None when the grill-with-ui session's state.json has a question that asks Approve spec in its last round and the design doc it
    names has a Constraints section (ADR 0040)."""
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
    return constraints_problem(state)


CONSTRAINTS = re.compile(r'^##\s+Constraints\b', re.M | re.I)


def design_doc(state: dict) -> Optional[Path]:
    """The design doc a grill-with-ui state names (`finished.doc`, else `doc`): an absolute path as it is; a relative one from the
    worker's checkout (the design branch's worktree, where approve runs), else from the session's project."""
    name = ((state.get('finished') or {}).get('doc') if isinstance(state.get('finished'), dict) else None) or state.get('doc')
    if not name:
        return None
    path = Path(str(name)).expanduser()
    if path.is_absolute():
        return path
    places = [Path.cwd() / path] + ([Path(state['project']).expanduser() / path] if state.get('project') else [])
    return next((p for p in places if p.is_file()), places[-1])


def constraints_problem(state: dict) -> Optional[str]:
    """None when the design doc the session names has a `## Constraints` section (ADR 0040, sf#828); `None` under it passes. Presence
    only: what counts as a constraint is the model's judgement (owner, 6 Dec 2026)."""
    fix = ('add a `## Constraints` section to the design doc: one line per limit, filter, cap, expiry, redaction or staff-managed control '
           'the spec adds, each marked with the owner\'s words that decided it or `proposed` (each proposed line a yes/no question in '
           'the Approve spec round), or `None` (ADR 0040)')
    doc = design_doc(state)
    if doc is None:
        return f'the grill state names no design doc (its "doc"): set it, then {fix}'
    try:
        text = doc.read_text(errors='replace')
    except OSError as err:
        return f'the design doc {doc} cannot be read ({err}): {fix}'
    if not CONSTRAINTS.search(text):
        return f'{doc} has no ## Constraints section: {fix}'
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


DESIGNER = '~/.agents/skills/design-os-designer'    # $DESIGN_OS_DESIGNER overrides (tests)


def design_check(evidence: str, repo_dir: str = '.') -> dict:
    """A UI PR's design check, from files (owner, 5 Dec 2026: decided by code): the design-os-designer evidence folder (its build.mjs
    manifest), the three-width look sheet look.mjs wrote, and validate.mjs (the ui gate) passing on that folder now. The repo's DESIGN.md
    is named when it has one. Returns {'record': ...} or {'problem': ...}."""
    import os
    import subprocess
    folder = Path(evidence).expanduser().resolve()
    try:
        manifest = json.loads((folder / 'manifest.json').read_text())
    except (OSError, ValueError):
        return {'problem': f'{folder} has no manifest.json: build the evidence folder with design-os-designer build.mjs --target <page>'}
    if manifest.get('skill') != 'design-os-designer':
        return {'problem': f'{folder}/manifest.json was not written by design-os-designer build.mjs'}
    sheet = folder / 'look-sheet.png'
    if not sheet.is_file() or sheet.stat().st_size == 0:
        return {'problem': f'{sheet} is missing: run design-os-designer look.mjs --evidence {folder} (375, 768 and 1440 px)'}
    skill = Path(os.environ.get('DESIGN_OS_DESIGNER') or DESIGNER).expanduser()
    try:
        done = subprocess.run([os.environ.get('NODE', 'node'), str(skill / 'validate.mjs'), '--evidence', str(folder)],
                              capture_output=True, text=True, check=False, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as err:
        return {'problem': f'validate.mjs could not run: {err}'}
    if done.returncode != 0:
        lines = (done.stdout + done.stderr).strip().splitlines()
        return {'problem': f'validate.mjs (the ui gate) exit {done.returncode}: ' + ' | '.join(lines[:6])}
    design_md = next((str(p) for p in (Path(repo_dir).expanduser().resolve() / 'DESIGN.md',) if p.is_file()), 'none')
    return {'record': f'{folder};sheet={sheet.name};validate=ok;design-md={design_md}', 'evidence': str(folder), 'design_md': design_md}
