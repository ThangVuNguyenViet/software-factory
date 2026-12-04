"""`dispatch doctor`: which Python runs the dispatcher, and whether it can load what the dispatcher needs (yaml, plistlib). Imports
nothing from the dispatcher, so it still works under an interpreter that cannot load the rest (macOS Homebrew python, sf#568)."""
from __future__ import annotations

import importlib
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
