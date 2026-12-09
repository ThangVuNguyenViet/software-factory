"""`dispatch doctor`: which Python runs the dispatcher, and whether it can load what the dispatcher needs (yaml, plistlib). Imports
nothing from the dispatcher, so it still works under an interpreter that cannot load the rest (macOS Homebrew python, sf#568)."""
from __future__ import annotations

import importlib
import re
from pathlib import Path
import os
import time
import json
import sys

NEEDED = ('yaml', 'plistlib')


def problems() -> list:
    out = []
    for name in NEEDED:
        try:
            importlib.import_module(name)
        except Exception as err:    # ImportError, or a broken pyexpat surfacing as another error
            out.append(f'cannot load {name}: {err}')
    return out


def report() -> tuple:
    """(exit code, text): the interpreter, then each module that does not load."""
    lines = [f'python: {sys.executable} ({sys.version.split()[0]})']
    bad = problems()
    lines += [f'fail: {p}' for p in bad]
    if bad:
        lines.append('run dispatch from a python that has pyyaml and a working pyexpat (the Mac: ~/.orca/bots/god/venv/bin/python)')
    return (1 if bad else 0), '\n'.join(lines)


REVIEWER_PACKAGE = 'npm:pi-subagents'
REVIEWER_MISSING = "the critic's reviewer tool (pi-subagents) is not installed in Pi; run bin/sf-install"


def pi_settings():
    from pathlib import Path
    return Path(os.environ.get('PI_SETTINGS') or '~/.pi/agent/settings.json').expanduser()


def reviewer_tool_installed(settings=None) -> bool:
    """Pi on this machine loads pi-subagents, the critic's reviewer tool (ADR 0034): it is in packages of Pi's settings (a source string,
    or {"source": ...}, with or without a version)."""
    try:
        data = json.loads((settings or pi_settings()).read_text() or '{}')
    except (OSError, ValueError):
        return False
    for p in (data.get('packages') or []) if isinstance(data, dict) else []:
        source = p.get('source') if isinstance(p, dict) else p
        if isinstance(source, str) and (source == REVIEWER_PACKAGE or source.startswith(REVIEWER_PACKAGE + '@')):
            return True
    return False


def research_check(worker, run=None) -> list:
    """One line when the research agent cannot answer (owner, 6 Dec 2026: a banned Antigravity account, no quota); the design session
    then uses the pi-subagents researcher on Sonnet. Empty when it answers, or when research is not on Antigravity."""
    import shutil
    import subprocess
    if worker is None or worker.agent != 'antigravity':
        return []
    run = run or subprocess.run
    agy = os.environ.get('DISPATCH_AGY') or shutil.which('agy') or os.path.expanduser('~/.local/bin/agy')
    try:
        done = run([agy, '-p', 'Reply with the word ok.', '--model', worker.model or ''], capture_output=True, text=True, check=False, timeout=90)
        ok = done.returncode == 0 and 'ok' in (done.stdout or '').lower()
        why = (done.stderr or done.stdout or '').strip().splitlines()[-1:] if not ok else []
    except (OSError, subprocess.TimeoutExpired) as err:
        ok, why = False, [str(err)]
    mark = research_down_file()
    if ok:
        mark.unlink(missing_ok=True)
        return []
    line = (f'research: agy {worker.model} does not answer ({(why[0] if why else "no output")[:120]}); design sessions use the '
            f'pi-subagents researcher on Sonnet until it does')
    mark.parent.mkdir(parents=True, exist_ok=True)
    mark.write_text(json.dumps({'at': time.time(), 'line': line}))
    return [line]


def research_down_file():
    from pathlib import Path
    state = os.environ.get('GOD_STATE_DIR') or Path(os.environ.get('GOD_HOME') or Path.home() / '.orca/bots/god') / 'state'
    return Path(state) / 'research-down.json'


def research_down(max_age: float = 36 * 3600) -> bool:
    """The last probe found agy failing (both Antigravity accounts banned, 6 Dec 2026): briefs then name only the Sonnet researcher, so no
    session starts an agy worker that stalls on a 403."""
    try:
        return time.time() - json.loads(research_down_file().read_text())['at'] < max_age
    except (OSError, ValueError, KeyError, TypeError):
        return False


def renamed_repos(repos, gh=None) -> list:
    """One line per repo GitHub now knows under another name (belluni became braise-ai, 6 Dec 2026): two names for one repo would make
    every issue two tasks."""
    import subprocess
    gh = gh or (lambda repo: subprocess.run(['gh', 'api', f'repos/{repo}', '-q', '.full_name'], capture_output=True, text=True, check=False).stdout.strip())
    out = []
    for repo in repos:
        real = gh(repo)
        if real and real.lower() != repo.lower():
            twice = ' and it is listed under both names' if any(r.lower() == real.lower() for r in repos) else ''
            out.append(f'repo {repo} is now {real} on GitHub{twice}: list it once, as {real}, in dispatcher.yaml')
    return out


GOD_PATH = re.compile(r'~/\.orca/bots/god/([A-Za-z0-9_.\-/]+)')
GOD_PATH_SOURCES = ('sdlc', 'dispatcher', 'bin', 'libexec', 'AGENTS.md')     # the briefs, the scripts they run, and the managed AGENTS block
CHAT_ONLY = ('.pi', 'venv', 'wiki')          # GOD's chat, its Python and the dream's wiki live only where GOD's chat does (the Mac)
WRITTEN_ON_USE = ('state', 'leftovers')      # created by the first write: the folder they go in must exist


def god_paths_check(sf=None, god=None) -> list:
    """#697: one line per ~/.orca/bots/god/<path> that software-factory's briefs and scripts name and this machine lacks (a worker on
    brother-vm ran its critic step with no review-gate.mjs). sf-install --check prints them, so `dispatch doctor` shows them per machine."""
    sf = Path(sf or os.environ.get('SOFTWARE_FACTORY') or '~/Workspace/software-factory').expanduser()
    god = Path(god or os.environ.get('GOD_HOME') or '~/.orca/bots/god').expanduser()
    chat = (god / '.pi' / 'extensions' / 'god-router.ts').exists()
    named = {}
    for top in GOD_PATH_SOURCES:
        root = sf / top
        files = [root] if root.is_file() else sorted(p for p in root.rglob('*') if p.is_file()) if root.is_dir() else []
        for f in files:
            if '__pycache__' in f.parts or f.name.startswith('test_') or '.test.' in f.name:
                continue
            try:
                text = f.read_text(errors='replace')
            except OSError:
                continue
            for m in GOD_PATH.finditer(text):
                rel = m.group(1).rstrip('./-')
                if rel:
                    named.setdefault(rel, f.relative_to(sf).as_posix())
    out = []
    for rel, where in sorted(named.items()):
        first = rel.split('/')[0]
        if first in CHAT_ONLY and not chat:
            continue
        need = god / rel if first not in WRITTEN_ON_USE else (god / rel).parent
        if not need.exists():
            out.append(f'GOD path ~/.orca/bots/god/{rel}: missing (named in {where}); run sf-install')
    return out
