"""Installs a folder's locked Node packages before a test runs code that imports them, as the gate's static steps do.

`bin/ship gate` runs "design diff" and "AO role tools" (ship.json) before "tests", so their installs are done when the suite runs there;
`python3 -m unittest` in a fresh worktree has no node_modules, and design/design-diff.mjs or pi/ao-role-tools/worker-gate.mjs then fail
to import. The commands are ship.json's own, so the tests use the same lockfile the gate does. An install that fails fails the test."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = {
    'design': ['pnpm', 'install', '--frozen-lockfile', '--silent'],
    'pi/ao-role-tools': ['npm', 'ci', '--ignore-scripts', '--legacy-peer-deps', '--silent'],
}


def ensure(folder):
    """Installs `folder`'s packages (a key of INSTALL) once, when its node_modules is missing."""
    where = ROOT / folder
    if (where / 'node_modules').is_dir():
        return
    done = subprocess.run(INSTALL[folder], cwd=where, capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(
            f'could not install {folder} packages ({" ".join(INSTALL[folder])}): {(done.stderr or done.stdout).strip()[-400:]}'
        )
