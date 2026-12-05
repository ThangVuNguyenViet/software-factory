"""`dispatch doctor`: which Python runs the dispatcher, and whether it can load what the dispatcher needs (yaml, plistlib). Imports
nothing from the dispatcher, so it still works under an interpreter that cannot load the rest (macOS Homebrew python, sf#568)."""
from __future__ import annotations

import importlib
import os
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
    if ok:
        return []
    return [f'research: agy {worker.model} does not answer ({(why[0] if why else "no output")[:120]}); design sessions use the '
            f'pi-subagents researcher on Sonnet until it does']
