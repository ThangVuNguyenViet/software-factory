"""Merged is live (sf#411): the software-factory checkout this machine runs from follows origin/main whatever merged it (the ship
command, `gh pr merge`, the web), and the queue keeper that keeps it there is loaded and passing.

    catch_up(root)                 fast-forward a clean checkout of main to origin/main; {checkout, behind, moved, from, to} or an
                                   `error` (it could not be brought there) or `skipped` (it is not on main: a worktree is never moved)
    keeper_service_install(root)   writes and loads the keeper service that runs `loop/scripts/keeper.py watch` from `root`: the
                                   LaunchAgent dev.dartdesk.queue-keeper on macOS, the systemd user unit sf-queue-keeper.service on
                                   Linux; a rerun with the service in place and loaded writes and loads nothing
    problems(root)                 what keeps merged work from going live: no checkout, not on main, behind origin/main, the keeper
                                   not loaded, or its last pass older than 15 minutes (pane/setup check runs it)

The keeper calls catch_up and then pane/profile_sync.py sync on every pass (keeper.keep_live); pane/profile_sync.py bootstrap installs
its service. SF_CHECKOUT replaces ~/Workspace/software-factory; SF_LAUNCHCTL and SF_SYSTEMCTL replace launchctl and systemctl; a test
that moves the service folder (SF_PANE_LAUNCH_AGENTS, SF_SYSTEMD_USER_DIR) without them never loads anything. Parses on Python 3.9.
"""

import calendar
import json
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

KEEPER_LABEL = 'dev.dartdesk.queue-keeper'
KEEPER_UNIT = 'sf-queue-keeper.service'
DAEMON_UNIT = 'pane-remote-daemon.service'
STALE_MINUTES = 15
LAST_PASS = Path('plans') / 'reports' / 'loop' / 'keeper' / 'last.json'


def pane_dir():
    return Path(os.environ.get('PANE_DIR') or Path.home() / '.pane').expanduser()


def platform():
    return os.environ.get('SF_PANE_PLATFORM') or ('darwin' if sys.platform == 'darwin' else 'linux')


def checkout():
    """The checkout this machine runs the factory from (pane/profile_sync.py bootstrap's default folder)."""
    return Path(os.environ.get('SF_CHECKOUT') or Path.home() / 'Workspace' / 'software-factory').expanduser()


def git(root, *args, timeout=120):
    try:
        return subprocess.run(['git', '-C', str(root), *args], capture_output=True, text=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as late:
        return subprocess.CompletedProcess(late.cmd, 124, '', f'git {" ".join(args)} took over {timeout}s')


def where(root):
    """(branch, None) for a checkout, or (None, why it is not one)."""
    root = Path(root)
    if not (root / '.git').exists():
        return None, f'no software-factory checkout at {root}'
    return git(root, 'rev-parse', '--abbrev-ref', 'HEAD').stdout.strip() or '?', None


def behind(root):
    """(commits behind origin/main after a fetch, None), or (None, why it could not be read)."""
    fetched = git(root, 'fetch', '-q', 'origin', 'main')
    if fetched.returncode:
        return None, f'git fetch origin main failed in {root}: {fetched.stderr.strip()[-300:]}'
    counted = git(root, 'rev-list', '--count', 'HEAD..origin/main')
    if counted.returncode:
        return None, f'{root} could not be compared with origin/main: {counted.stderr.strip()[-300:]}'
    return int(counted.stdout.strip() or 0), None


def catch_up(root):
    """Fast-forwards `root` to origin/main when it is a checkout of main that is behind. Never moves another branch, never merges."""
    root = Path(root)
    branch, missing = where(root)
    if missing:
        return {'checkout': str(root), 'moved': False, 'error': missing}
    if branch != 'main':
        return {'checkout': str(root), 'moved': False, 'skipped': f'{root} is on {branch}, not main: it is left as it is'}
    count, why = behind(root)
    if why:
        return {'checkout': str(root), 'moved': False, 'error': why}
    before = git(root, 'rev-parse', 'HEAD').stdout.strip()
    done = {'checkout': str(root), 'behind': count, 'moved': False, 'from': before, 'to': before}
    if count == 0:
        return done
    merged = git(root, 'merge', '-q', '--ff-only', 'origin/main')
    if merged.returncode:
        return {**done, 'error': f'{root} could not be brought to origin/main: {(merged.stderr or merged.stdout).strip()[-300:]}'}
    return {**done, 'moved': True, 'to': git(root, 'rev-parse', 'HEAD').stdout.strip()}


# The keeper's service ---------------------------------------------------------------------------------------------------------


def launch_agents():
    return Path(os.environ.get('SF_PANE_LAUNCH_AGENTS') or Path.home() / 'Library' / 'LaunchAgents')


def systemd_user_dir():
    return Path(os.environ.get('SF_SYSTEMD_USER_DIR') or Path.home() / '.config' / 'systemd' / 'user')


def launchctl():
    return os.environ.get('SF_LAUNCHCTL') or 'launchctl'


def systemctl():
    return os.environ.get('SF_SYSTEMCTL') or 'systemctl'


def may_load():
    """False when a test moved the service folder but not the service manager: its files are never loaded for real."""
    if platform() == 'darwin':
        return bool(os.environ.get('SF_LAUNCHCTL') or not os.environ.get('SF_PANE_LAUNCH_AGENTS'))
    return bool(os.environ.get('SF_SYSTEMCTL') or not os.environ.get('SF_SYSTEMD_USER_DIR'))


def launch_agent(root, home=None, pane=None):
    """The keeper's LaunchAgent for the checkout at `root` (launchd/dev.dartdesk.queue-keeper.plist is this for the owner's Mac)."""
    home = Path(home or Path.home())
    pane = Path(pane or pane_dir())
    path = ':'.join([str(pane / 'bin'), '/opt/homebrew/bin', str(home / '.local' / 'bin'), '/usr/bin', '/bin', '/usr/sbin', '/sbin'])
    log = home / 'Library' / 'Logs' / 'queue-keeper.log'
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{KEEPER_LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/python3</string>
    <string>{Path(root) / 'loop' / 'scripts' / 'keeper.py'}</string>
    <string>watch</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PANE_DIR</key><string>{pane}</string>
    <key>PATH</key><string>{path}</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""


def systemd_unit(root):
    python = '/usr/bin/python3' if Path('/usr/bin/python3').is_file() else sys.executable
    script = shlex.quote(str(Path(root) / 'loop' / 'scripts' / 'keeper.py'))
    return f"""[Unit]
Description=software-factory queue keeper: keeps the checkout at origin/main, installs the profiles, starts workable tickets
After={DAEMON_UNIT}

[Service]
Type=simple
Environment=PANE_DIR={pane_dir()}
ExecStart=/bin/sh -lc 'PATH={shlex.quote(str(pane_dir() / 'bin'))}:$PATH exec {python} {script} watch'
Restart=always
RestartSec=30

[Install]
WantedBy=default.target
"""


def keeper_loaded(run=subprocess.run):
    """True when the service manager has the keeper loaded (launchd) or active (systemd)."""
    try:
        if platform() == 'darwin':
            done = run([launchctl(), 'print', f'gui/{os.getuid()}/{KEEPER_LABEL}'], capture_output=True, text=True, timeout=30, check=False)
            return done.returncode == 0
        done = run([systemctl(), '--user', 'is-active', KEEPER_UNIT], capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return done.stdout.strip() == 'active'


def write_if_changed(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text() == text:
        return False
    path.write_text(text)
    return True


def keeper_service_install(root, run=subprocess.run):
    """Writes the keeper's service for `root` and loads it when it changed or is not loaded. Returns {written: [...], loaded: bool}."""
    quiet = {'capture_output': True, 'text': True, 'timeout': 60, 'check': False}
    if platform() == 'darwin':
        path = launch_agents() / f'{KEEPER_LABEL}.plist'
        written = write_if_changed(path, launch_agent(root))
        if not may_load():
            return {'written': [str(path)] if written else [], 'loaded': False}
        if written or not keeper_loaded(run):
            uid = os.getuid()
            run([launchctl(), 'bootout', f'gui/{uid}/{KEEPER_LABEL}'], **quiet)
            run([launchctl(), 'bootstrap', f'gui/{uid}', str(path)], **quiet)
        return {'written': [str(path)] if written else [], 'loaded': keeper_loaded(run)}
    path = systemd_user_dir() / KEEPER_UNIT
    written = write_if_changed(path, systemd_unit(root))
    if not may_load():
        return {'written': [str(path)] if written else [], 'loaded': False}
    if written:
        run([systemctl(), '--user', 'daemon-reload'], **quiet)
        run([systemctl(), '--user', 'enable', '--now', KEEPER_UNIT], **quiet)
        run([systemctl(), '--user', 'restart', KEEPER_UNIT], **quiet)  # an older unit already running starts again on the new one
    elif not keeper_loaded(run):
        run([systemctl(), '--user', 'enable', '--now', KEEPER_UNIT], **quiet)
    return {'written': [str(path)] if written else [], 'loaded': keeper_loaded(run)}


# The check ---------------------------------------------------------------------------------------------------------------------


def last_pass(root):
    """When the keeper running from `root` last finished a pass (seconds since the epoch), or None."""
    path = Path(root) / LAST_PASS
    try:
        return calendar.timegm(time.strptime(json.loads(path.read_text())['at'], '%Y-%m-%dT%H:%M:%SZ'))
    except (OSError, ValueError, KeyError, TypeError):
        return path.stat().st_mtime if path.is_file() else None


def checkout_problems(root):
    branch, missing = where(root)
    if missing:
        return [f'{missing}: run pane/setup bootstrap']
    if branch != 'main':
        return [f'{root} is on {branch}, not main: the keeper only fast-forwards main, so merged work is not live here']
    count, why = behind(root)
    if why:
        return [why]
    if count:
        s = '' if count == 1 else 's'
        return [f'{root} is {count} commit{s} behind origin/main: the queue keeper fast-forwards it on its next pass (is it running?)']
    return []


def keeper_problems(root, now=None):
    name = f'{KEEPER_LABEL}' if platform() == 'darwin' else KEEPER_UNIT
    if not keeper_loaded():
        return [f'the queue keeper ({name}) is not loaded, so merged work does not go live: run pane/setup bootstrap']
    at = last_pass(root)
    if at is None:
        return [f'the queue keeper has never finished a pass from {root} (no {LAST_PASS}): read its log']
    age = int(((time.time() if now is None else now) - at) // 60)
    if age >= STALE_MINUTES:
        return [f"the queue keeper's last pass was {age} min ago (over {STALE_MINUTES}): it is stuck or failing, read its log"]
    return []


def problems(root=None):
    """Every reason merged work is not live on this machine, one line each; [] when it is."""
    root = Path(root or checkout())
    found = checkout_problems(root)
    if where(root)[1]:
        return found
    return found + keeper_problems(root)
