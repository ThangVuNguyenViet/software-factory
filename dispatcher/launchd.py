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


def plist_path(plist_dir=None) -> Path:
    return Path(plist_dir or Path.home() / 'Library/LaunchAgents') / f'{LABEL}.plist'


def build(state=None, config=None) -> dict:
    args = [sys.executable, str(ROOT / 'bin' / 'dispatch')]
    if config:
        args += ['--config', str(config)]
    if state:
        args += ['--state', str(state)]
    log = Path(state or Path.home() / '.orca/bots/god') / 'tick.log'
    return {'Label': LABEL, 'ProgramArguments': args + ['tick'], 'RunAtLoad': True, 'StartInterval': INTERVAL,
            'WorkingDirectory': str(ROOT), 'StandardOutPath': str(log), 'StandardErrorPath': str(log),
            'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin')}}


def _ctl(*args):
    subprocess.run(['launchctl', *args], capture_output=True, text=True, check=False)


def install(plist_dir=None, state=None, config=None) -> Path:
    path = plist_path(plist_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    _ctl('bootout', f'gui/{os.getuid()}', str(path))          # reload if already loaded
    path.write_bytes(plistlib.dumps(build(state, config)))
    _ctl('bootstrap', f'gui/{os.getuid()}', str(path))
    return path


def uninstall(plist_dir=None) -> bool:
    path = plist_path(plist_dir)
    _ctl('bootout', f'gui/{os.getuid()}', str(path))
    existed = path.exists()
    path.unlink(missing_ok=True)
    return existed
