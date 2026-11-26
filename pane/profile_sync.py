#!/usr/bin/env python3
"""Keeps the Pane profiles on this machine at software-factory's: pane/setup install, run on its own, and its drift check on a heartbeat.

    profile_sync.py sync [--no-card]   install (never --replace), then the drift check. Drift that has not healed for 15 minutes
                                       raises ONE card to the person per drifted set (names of the profiles and skills that
                                       differ); --no-card only installs and records. Exit 1 while drift remains
    profile_sync.py follow             sync once, then again on each agent.idle or panel.exited event from Pane (a run that was
                                       holding a profile may have ended) and on a heartbeat every SF_PROFILE_SYNC_HEARTBEAT seconds
                                       (default 120); ends when Pane's stream ends, so its service restarts it with Pane
    profile_sync.py card --key <key>   the card for one drifted set, and what its answer does (sync starts it detached)
    profile_sync.py service install    starts `follow` with Pane: a LaunchAgent (dev.dartdesk.profile-sync, RunAtLoad, KeepAlive) on
                                       macOS; on Linux a systemd user service bound to pane-remote-daemon (PartOf, WantedBy) and a
                                       drop-in giving pane-remote-daemon `ExecStartPre=-… sync --no-card`, so every Pane start installs
    profile_sync.py bootstrap [--dir D] a new machine: clone software-factory (or fast-forward a clean checkout of main) into D (default
                                       ~/Workspace/software-factory), install the profiles from it, its service, and the queue keeper's
                                       service, loaded (pane/live.py, sf#411). Rerunning it changes nothing that is already in place
                                       (pane/setup bootstrap runs it)

The card (pane/cards.py, pane/choices.py: 3 answers, one recommended):
    Swap now           pane/setup install --replace: the runs under way read the new file at their next step
    Wait for the run   nothing now; the next idle event or heartbeat installs once no run holds it (recommended while a run holds it)
    Hold these         keep the installed versions: no install and no card for this set until the set of drifted files changes
The record is <PANE_DIR>/profile-sync.json: since (when this drift was first seen), key, carded, answer, last.

PANE_DIR picks the Pane (~/.pane on the Mac, ~/.pane_remote on the brother's VM). The tests replace the clock (SF_PROFILE_SYNC_NOW),
runpane (SF_RUNPANE), the service folders (SF_PANE_LAUNCH_AGENTS, SF_SYSTEMD_USER_DIR), the platform (SF_PANE_PLATFORM) and git's origin
(SF_REPO_URL). Parses on Python 3.9 (macOS's /usr/bin/python3, which launchd runs).
"""

import argparse
import fcntl
import hashlib
import json
import os
import queue
import shlex
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SETUP = HERE / 'setup'
HEAL = 15 * 60  # seconds drift may last before the person is asked
HEARTBEAT = 120
WAKE = ('agent.idle', 'panel.exited')
CURSOR = 'sf-profile-sync'
LABEL = 'dev.dartdesk.profile-sync'
UNIT = 'sf-profile-sync.service'
DAEMON_UNIT = 'pane-remote-daemon.service'
REPO_URL = 'https://github.com/ThangVuNguyenViet/software-factory.git'
SWAP, WAIT, HOLD = 'Swap now', 'Wait for the run to end', 'Hold these versions'

sys.path.insert(0, str(HERE))


def pane_dir():
    return Path(os.environ.get('PANE_DIR') or Path.home() / '.pane').expanduser()


def now():
    return float(os.environ.get('SF_PROFILE_SYNC_NOW') or time.time())


def stamp(seconds):
    return datetime.fromtimestamp(seconds, timezone.utc).isoformat(timespec='seconds')  # noqa: UP017 (Python 3.9)


def runpane_bin():
    if os.environ.get('SF_RUNPANE'):
        return os.environ['SF_RUNPANE']
    shim = pane_dir() / 'bin' / 'runpane'
    return str(shim) if shim.is_file() else 'runpane'


def record_path():
    return pane_dir() / 'profile-sync.json'


def load():
    try:
        return json.loads(record_path().read_text())
    except (OSError, ValueError):
        return {}


def save(record):
    path = record_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(record, indent=1) + '\n')
    temp.replace(path)


class Locked:
    """One sync at a time per PANE_DIR (the heartbeat, an idle event and a merge may meet)."""

    def __enter__(self):
        path = pane_dir() / 'profile-sync.lock'
        path.parent.mkdir(parents=True, exist_ok=True)
        self.handle = open(path, 'w')
        fcntl.flock(self.handle, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        fcntl.flock(self.handle, fcntl.LOCK_UN)
        self.handle.close()


def setup(*args, root=ROOT):
    env = {**os.environ, 'PANE_DIR': str(pane_dir()), 'SF_RUNPANE': runpane_bin()}
    return subprocess.run([sys.executable, str(root / 'pane' / 'setup'), *args], capture_output=True, text=True, env=env, check=False)


def install(replace=False):
    """pane/setup install --json: {installed, skills, kept, disabled}, or {error} when it failed."""
    done = setup('install', '--json', *(['--replace'] if replace else []))
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'error': (done.stderr or done.stdout).strip()[-400:] or f'exit {done.returncode}'}


def drift():
    done = setup('check', '--drift', '--json')
    try:
        return json.loads(done.stdout)['drift']
    except (ValueError, KeyError):
        return [{'kind': 'check', 'name': 'pane/setup', 'line': f'the drift check failed: {(done.stderr or done.stdout).strip()[-300:]}'}]


def key_of(found):
    """The drifted set: which profiles and skills differ, not their hashes, so one card stands for the set however often it changes."""
    names = sorted(f'{item["kind"]}:{item["name"]}' for item in found)
    return hashlib.sha256('\n'.join(names).encode()).hexdigest()[:12]


def sync(card=True, popen=subprocess.Popen):
    """Install, then the drift check; returns {installed, kept, drift, key, since, carded}. A held set is not installed."""
    with Locked():
        record = load()
        held = record.get('answer') == HOLD and record.get('key') == key_of(drift())
        done = {'held': True} if held else install()
        found = drift()
        at = now()
        if not found:
            record = {'last': stamp(at)}
            save(record)
            return {**done, 'drift': [], 'key': None, 'since': None, 'carded': False}
        key = key_of(found)
        if record.get('key') != key:
            record = {'key': key, 'since': at}
        record.update(last=stamp(at), drift=[item['line'] for item in found], kept=done.get('kept') or [], error=done.get('error'))
        carded = False
        if card and at - record['since'] >= HEAL and not record.get('carded'):
            record['carded'] = stamp(at)
            post_card(key, popen)
            carded = True
        save(record)
        return {**done, 'drift': found, 'key': key, 'since': record['since'], 'carded': carded}


def post_card(key, popen=subprocess.Popen):
    """The card waits for the person, so it runs detached; its answer is acted on there (`card`)."""
    log = pane_dir() / 'logs' / 'profile-sync.log'
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, 'a') as out:
        popen(
            [sys.executable, str(Path(__file__).resolve()), 'card', '--key', key],
            stdout=out,
            stderr=subprocess.STDOUT,
            env={**outside_env(), 'PANE_DIR': str(pane_dir()), 'PANE_RUNPANE_BIN': runpane_bin()},
            start_new_session=True,
        )


TAB_VARS = ('PANE_SESSION_DIR', 'PANE_ORCHESTRATION_SESSION_ID', 'PANE_PANEL_ID', 'PANE_SESSION_ID')


def outside_env():
    """The environment without the Pane tab a sync may have started in (a merge in an agent's tab): the card is the machine's, so it
    goes out as a script outside any tab (pane/cards.py asker 'outside'), never as that tab's blocked report."""
    return {k: v for k, v in os.environ.items() if k not in TAB_VARS}


def card_args(record):
    """The card for the drifted set in `record`: 3 answers, one recommended (Wait while a run holds a profile, else Swap now)."""
    kept = record.get('kept') or []
    holding = sorted({run for item in kept for run in item.get('runs') or []})
    why = (
        f'run {", ".join(holding)} still uses it'
        if holding
        else (f'install fails: {record["error"]}' if record.get('error') else 'it was not swapped')
    )
    lines = record.get('drift') or []
    title = f'Pane profiles on {pane_dir().name} differ from software-factory for 15 min ({len(lines)} files)'
    wait_first = bool(holding)
    choices = [
        {'label': SWAP, 'detail': 'pane/setup install --replace now: runs under way read the new file at their next step'},
        {'label': WAIT, 'detail': 'Install on its own once no run holds the profile'},
        {'label': HOLD, 'detail': 'Keep the installed versions; no install and no card until other files differ'},
    ]
    choices[1 if wait_first else 0]['recommended'] = True
    context = f'Not swapped because {why}. ' + '; '.join(lines)
    return ['--ui', 'options', '--title', title[:150], '--context', context[:900], '--choices', json.dumps(choices)]


def card(key, ask=None):
    """Asks about one drifted set and acts on the answer. Returns the answer, or None when the set moved on before it came."""
    import cards

    ask = ask or cards.ask
    record = load()
    if record.get('key') != key:
        return None
    try:
        result = ask(card_args(record))
    except cards.Unavailable as why:
        with Locked():
            record = load()
            if record.get('key') == key:
                record.pop('carded', None)  # the next heartbeat asks again
                save(record)
        print(f'the card was not shown: {why}')
        return None
    answer = (cards.picks(result, 1) or [''])[0]
    with Locked():
        record = load()
        if record.get('key') != key:
            return None
        record['answer'] = answer
        save(record)
    if answer == SWAP:
        print(json.dumps(install(replace=True)))
    return answer


def follow_command():
    return [
        runpane_bin(),
        'watch',
        '--follow',
        '--json',
        '--kinds',
        ','.join(WAKE),
        '--as',
        CURSOR,
        '--min-interval',
        '0',
        '--expire-after',
        '0',
    ]


def follow(heartbeat=None, popen=subprocess.Popen, rounds=None):
    """sync now, then on each wake event and each quiet heartbeat. Returns the stream's exit status. `rounds` stops a test."""
    heartbeat = float(heartbeat or os.environ.get('SF_PROFILE_SYNC_HEARTBEAT') or HEARTBEAT)
    print(json.dumps(sync()), flush=True)
    stream = popen(follow_command(), stdout=subprocess.PIPE, text=True)
    lines = queue.Queue()

    def pump():
        for line in stream.stdout:
            lines.put(line)
        lines.put(None)

    threading.Thread(target=pump, daemon=True).start()
    done = 0
    while rounds is None or done < rounds:
        try:
            line = lines.get(timeout=heartbeat)
        except queue.Empty:
            line = ''
        if line is None:
            break
        if line and not wakes(line):
            continue
        print(json.dumps(sync()), flush=True)
        done += 1
    return stream.wait()


def wakes(line):
    try:
        entry = json.loads(line)
    except ValueError:
        return False
    return isinstance(entry, dict) and entry.get('kind') in WAKE


def platform():
    return os.environ.get('SF_PANE_PLATFORM') or ('darwin' if sys.platform == 'darwin' else 'linux')


def python():
    return '/usr/bin/python3' if Path('/usr/bin/python3').is_file() else sys.executable


def launch_agent(root):
    script = root / 'pane' / 'profile_sync.py'
    home = Path.home()
    path = ':'.join([str(pane_dir() / 'bin'), '/opt/homebrew/bin', str(home / '.local' / 'bin'), '/usr/bin', '/bin', '/usr/sbin', '/sbin'])
    log = home / 'Library' / 'Logs' / 'profile-sync.log'
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{python()}</string>
    <string>{script}</string>
    <string>follow</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PANE_DIR</key><string>{pane_dir()}</string>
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


def systemd_units(root):
    """{relative path: text} for the Linux service and the pane-remote-daemon drop-in."""
    script = shlex.quote(str(root / 'pane' / 'profile_sync.py'))
    env = f'Environment=PANE_DIR={pane_dir()}'
    return {
        UNIT: f"""[Unit]
Description=Keep Pane's profiles at software-factory's (pane/profile_sync.py follow)
After={DAEMON_UNIT}
PartOf={DAEMON_UNIT}

[Service]
Type=simple
{env}
ExecStart=/bin/sh -lc 'exec {python()} {script} follow'
Restart=always
RestartSec=30

[Install]
WantedBy={DAEMON_UNIT}
""",
        f'{DAEMON_UNIT}.d/sf-profile-sync.conf': f"""[Service]
ExecStartPre=-/bin/sh -lc 'PANE_DIR={pane_dir()} {python()} {script} sync --no-card'
""",
    }


def write_if_changed(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_file() and path.read_text() == text:
        return False
    path.write_text(text)
    return True


def service_install(root=ROOT, run=subprocess.run):
    """Writes the service that runs `follow` with Pane and loads it. Returns {written: [...], loaded: bool}; unchanged files are
    neither written nor reloaded, so a rerun is a no-op."""
    written = []
    if platform() == 'darwin':
        folder = Path(os.environ.get('SF_PANE_LAUNCH_AGENTS') or Path.home() / 'Library' / 'LaunchAgents')
        plist = folder / f'{LABEL}.plist'
        if write_if_changed(plist, launch_agent(root)):
            written.append(str(plist))
            if not os.environ.get('SF_PANE_LAUNCH_AGENTS'):
                uid = str(os.getuid())
                run(['launchctl', 'bootout', f'gui/{uid}/{LABEL}'], capture_output=True, check=False)
                run(['launchctl', 'bootstrap', f'gui/{uid}', str(plist)], capture_output=True, check=False)
        return {'written': written, 'loaded': bool(written)}
    folder = Path(os.environ.get('SF_SYSTEMD_USER_DIR') or Path.home() / '.config' / 'systemd' / 'user')
    for name, text in systemd_units(root).items():
        if write_if_changed(folder / name, text):
            written.append(str(folder / name))
    if written and not os.environ.get('SF_SYSTEMD_USER_DIR'):
        run(['systemctl', '--user', 'daemon-reload'], capture_output=True, check=False)
        run(['systemctl', '--user', 'enable', '--now', UNIT], capture_output=True, check=False)
    return {'written': written, 'loaded': bool(written)}


def git(*args, cwd=None):
    return subprocess.run(['git', *args], capture_output=True, text=True, cwd=cwd, check=False)


def bootstrap(folder, run=subprocess.run):
    """Clone or fast-forward software-factory at main in `folder`, install from it, install its service. Returns what it did."""
    folder = Path(folder).expanduser()
    url = os.environ.get('SF_REPO_URL') or REPO_URL
    if not (folder / '.git').exists():
        folder.parent.mkdir(parents=True, exist_ok=True)
        cloned = git('clone', '--branch', 'main', url, str(folder))
        if cloned.returncode:
            return {'error': f'git clone {url} failed: {cloned.stderr.strip()[-300:]}'}
        moved = 'cloned'
    else:
        branch = git('rev-parse', '--abbrev-ref', 'HEAD', cwd=folder).stdout.strip()
        if branch != 'main':
            return {'error': f'{folder} is on {branch}, not main: check out main there, or bootstrap into another --dir'}
        before = git('rev-parse', 'HEAD', cwd=folder).stdout.strip()
        fetched = git('fetch', '-q', 'origin', 'main', cwd=folder)
        merged = git('merge', '-q', '--ff-only', 'origin/main', cwd=folder) if fetched.returncode == 0 else fetched
        if merged.returncode:
            return {'error': f'{folder} could not be brought to origin/main: {merged.stderr.strip()[-300:]}'}
        moved = 'updated' if git('rev-parse', 'HEAD', cwd=folder).stdout.strip() != before else 'unchanged'
    installed = install_from(folder)
    service = service_install(root=folder, run=run)
    import live  # sf#411: the queue keeper keeps this checkout at origin/main and installs from it on every pass

    keeper = live.keeper_service_install(folder)
    return {'checkout': str(folder), 'git': moved, 'install': installed, 'service': service, 'keeper': keeper}


def install_from(root):
    done = setup('install', '--json', root=root)
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return {'error': (done.stderr or done.stdout).strip()[-400:]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    syncing = sub.add_parser('sync')
    syncing.add_argument('--no-card', action='store_true')
    sub.add_parser('follow')
    carding = sub.add_parser('card')
    carding.add_argument('--key', required=True)
    service = sub.add_parser('service')
    service.add_argument('action', choices=['install'])
    booting = sub.add_parser('bootstrap')
    booting.add_argument('--dir', default=str(Path.home() / 'Workspace' / 'software-factory'))
    args = parser.parse_args(argv)
    if args.command == 'sync':
        done = sync(card=not args.no_card)
        print(json.dumps(done))
        return 1 if done['drift'] else 0
    if args.command == 'follow':
        return follow()
    if args.command == 'card':
        print(json.dumps({'answer': card(args.key)}))
        return 0
    if args.command == 'service':
        print(json.dumps(service_install()))
        return 0
    done = bootstrap(args.dir)
    print(json.dumps(done))
    return 1 if done.get('error') else 0


if __name__ == '__main__':
    sys.exit(main())
