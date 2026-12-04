"""The launchd agent that runs `bin/dispatch tick` at login and every 10 minutes (ADR 0017). No model call: the agent runs the
dispatcher only. One command installs it, one removes it; both are safe to repeat."""
from __future__ import annotations

import os
import plistlib
import subprocess
import sys
from pathlib import Path

LABEL = 'com.software-factory.dispatch'
INTERVAL = 600
ROOT = Path(__file__).resolve().parent.parent


def label(dry_run=False) -> str:
    return LABEL + '-dry' if dry_run else LABEL


def plist_path(plist_dir=None, dry_run=False) -> Path:
    return Path(plist_dir or Path.home() / 'Library/LaunchAgents') / f'{label(dry_run)}.plist'


def build(state=None, config=None, dry_run=False) -> dict:
    args = [sys.executable, str(ROOT / 'bin' / 'dispatch')]
    if config:
        args += ['--config', str(config)]
    if state:
        args += ['--state', str(state)]
    log = Path(state or Path.home() / '.orca/bots/god') / ('tick-dry.log' if dry_run else 'tick.log')
    # the live agent keeps the loop's Orca terminal alive (dispatcher/host.py); only the dry-run agent still ticks itself
    return {'Label': label(dry_run), 'ProgramArguments': args + (['tick', '--dry-run'] if dry_run else ['ensure-loop']), 'RunAtLoad': True, 'StartInterval': INTERVAL,
            'WorkingDirectory': str(ROOT), 'StandardOutPath': str(log), 'StandardErrorPath': str(log),
            'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin')}}


def _ctl(*args):
    subprocess.run(['launchctl', *args], capture_output=True, text=True, check=False)


def install(plist_dir=None, state=None, config=None, dry_run=False, load=True) -> Path:
    """The dry-run agent (ticket #524) has its own label and plist and ticks with --dry-run; the live one is installed at the cut-over.
    load=False only writes the plist."""
    path = plist_path(plist_dir, dry_run)
    path.parent.mkdir(parents=True, exist_ok=True)
    if load:
        _ctl('bootout', f'gui/{os.getuid()}', str(path))          # reload if already loaded
    path.write_bytes(plistlib.dumps(build(state, config, dry_run)))
    if load:
        _ctl('bootstrap', f'gui/{os.getuid()}', str(path))
    return path


def uninstall(plist_dir=None, dry_run=False) -> bool:
    path = plist_path(plist_dir, dry_run)
    _ctl('bootout', f'gui/{os.getuid()}', str(path))
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed
