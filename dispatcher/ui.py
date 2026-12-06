"""Whether a task has screens is decided by code from facts, never by a label someone has to remember (owner, 5 Dec 2026):
the repo's ship.json `ui.globs` (default globs when a repo has none) matched against the PR's real files, and the design session
(grill-with-ui state.json: `today.kind == "screens"` or a prototype visual). The `ui` label is written for people to see; nothing reads it.

Artifacts in the task's workers block (written by code only):
  ui-session       'prototype'   the design session drew a prototype the owner saw (grill-ready, approve); Today screens never count
  prototype-shown  '<version>'               the session's prototype the owner saw before Approve spec (covers the prototype gate)
  ui-files         'a.tsx,b.css' | ''        UI files the PR changes, '' for none (the tick reads the PR; the PR's files decide)
  ui-guess         'yes' | 'no'              the cheap model's answer before any fact (dispatcher/classify.py), with ui-guess-why
  design-check     '<evidence folder>'       `dispatch design-check` passed for a UI PR (design-os-designer evidence)"""
from __future__ import annotations

import fnmatch
import json
import re
import shlex
import subprocess
from pathlib import Path
from typing import Iterable, List, Optional

# Used only when a repo's ship.json has no ui.globs key (an explicit empty list means the repo has no screens).
DEFAULT_GLOBS = (
    'lib/**/widgets/**', 'lib/**/screens/**', 'lib/**/pages/**', 'lib/**/presentation/**', 'lib/**/views/**',
    'lib/**/*_screen.dart', 'lib/**/*_page.dart', 'lib/**/*_widget.dart', 'lib/**/*_view.dart',
    '**/*.tsx', '**/*.jsx', '**/*.vue', '**/*.svelte', '**/*.astro', '**/*.css', '**/*.scss', '**/*.html',
)
TESTS = re.compile(r'(^|/)(test|tests|__tests__|e2e|integration_test|goldens?|fixtures|testdata)/|\.(test|spec|stories)\.\w+$|_test\.dart$')
# Owner-reading pages, never product screens: research write-ups, review pages, plans and their diagrams (the 5 Dec replay counted
# paino's docs/research/*.html as UI)
DOCS = re.compile(r'(^|/)(docs|plans|research|reports|diagrams|adr)/')


def _expand(glob: str) -> List[str]:
    m = re.search(r'\{([^{}]*)\}', glob)
    if not m:
        return [glob]
    return [g for choice in m.group(1).split(',') for g in _expand(glob[:m.start()] + choice + glob[m.end():])]


def matches(path: str, globs: Iterable[str]) -> bool:
    """fnmatch (its * crosses /) over each brace alternative; `**/` also matches no folder (libexec/carry.py ui_path)."""
    for glob in globs or ():
        for one in _expand(glob):
            if fnmatch.fnmatchcase(path, one) or fnmatch.fnmatchcase(path, one.replace('**/', '')):
                return True
    return False


def checkout(repo: str) -> Path:
    return Path('~/Workspace').expanduser() / repo.split('/')[-1]


def repo_globs(repo: str, root: Optional[Path] = None) -> Optional[tuple]:
    """ship.json ui.globs of the repo's checkout on this machine; None when the repo sets none (no ship.json, or no ui.globs key)."""
    try:
        data = json.loads(((root or checkout(repo)) / 'ship.json').read_text())
    except (OSError, ValueError):
        return None
    globs = (data.get('ui') or {}).get('globs') if isinstance(data, dict) else None
    return tuple(globs) if isinstance(globs, list) else None


def globs_for(repo: str, root: Optional[Path] = None) -> tuple:
    found = repo_globs(repo, root)
    return DEFAULT_GLOBS if found is None else found


def ui_files(paths: Iterable, globs: Iterable[str]) -> List[str]:
    """The UI files among `paths` (dicts with path, or strings); test files never count."""
    out = []
    for p in paths:
        path = p.get('path', '') if isinstance(p, dict) else str(p)
        if path and not TESTS.search(path) and not DOCS.search(path) and matches(path, globs):
            out.append(path)
    return out


def _read_state(session, machine: Optional[str]) -> Optional[dict]:
    path = Path(session).expanduser() / 'state.json'
    try:
        if path.exists() or not machine or machine == 'local':
            return json.loads(path.read_text())
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', machine, f'cat {shlex.quote(str(path))}'],
                              capture_output=True, text=True, check=False, timeout=30)
        return json.loads(done.stdout) if done.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def session_facts(session, machine: Optional[str] = None) -> dict:
    """What a grill-with-ui session showed: {'ui-session': 'prototype', 'prototype-shown': '<version>'}; empty when it drew none.
    The session may live on another machine (a VM worker's design session): its state.json is read over ssh."""
    if not session:
        return {}
    state = _read_state(session, machine)
    if not isinstance(state, dict):
        return {}
    out = {}
    visual = state.get('visual') if isinstance(state.get('visual'), dict) else {}
    today = state.get('today') if isinstance(state.get('today'), dict) else {}
    if visual.get('kind') == 'prototype' and int(visual.get('version') or 0) >= 1:
        out['ui-session'] = 'prototype'
        out['prototype-shown'] = str(visual.get('version'))
    # The Today view's current screens are context every page shows (AGENTS.md), never evidence the task changes a screen: paino#144, a
    # research survey, went to the prototype step on 6 Dec 2026 because its page showed today's app. Only a drawn prototype counts.
    return out


def from_artifacts(artifacts: dict) -> bool:
    """task.ui. Facts beat the guess: once the PR is read its files decide (ui-files, '' for none); before that the design session
    (screens or a prototype); with neither, the cheap model's one answer (ui-guess, dispatcher/classify.py)."""
    if 'ui-files' in artifacts:
        return bool(artifacts['ui-files'])
    return bool(artifacts.get('ui-session')) or artifacts.get('ui-guess') == 'yes'
