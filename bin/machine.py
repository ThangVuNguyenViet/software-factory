"""What this Mac has left, and how much each project may take: shared by bin/capacity, bin/reap-orphans, bin/retire-idle and
bin/disk-report. Reads only.

Limits come from the `capacity` object of a project's ship.json (its checkout on this Mac), over these defaults:

  maxWorkers           6   live worker sessions in the project before a spawn is refused
  maxSessionsMachine   12  live agent sessions on this Mac, every project and standalone, orchestrators included: memory is shared
  maxWorktrees         15  AO worktrees of the project ($AO_DATA_DIR/worktrees/<project>) before a spawn is refused; bin/prune-worktrees
                           removes those of exited and terminated sessions
  previewServers       []  regular expressions for the project's preview servers (hackathon: "serve-studio-preview[.]mjs"); one whose
                           parent has exited is a leftover that bin/gate-census lists and bin/reap-orphans stops
  memoryPressureLevel  3   refuse at this macOS pressure level or above (macOS reports 1 normal, 2 warning, 4 critical)
  swapPercent          80  refuse when more than this share of swap is in use
  diskFloorGiB         10  refuse, and bin/disk-report alerts, below this much free disk
  idleHours            2   bin/retire-idle archives a worker idle this long with everything pushed and no open PR
  softDiskGiB, softSwapPercent   25, 85  bin/cleanup's soft line: under this free disk or over this swap, clean up
  hardDiskGiB, hardSwapPercent   10, 95  bin/cleanup's hard line: the same clean-up, reported as urgent (owner, item 13, 2026-11-13)

Environment: AO (the ao binary), CAPACITY_SYSCTL and CAPACITY_DF (the sysctl and df binaries), CAPACITY_DISK_PATH (the volume to
measure, default HOME), AO_DATA_DIR (where the owner's override lives), CAPACITY_NOW (a fixed ISO time, for tests).
"""

import datetime
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

DEFAULTS = {
    'softDiskGiB': 25,
    'softSwapPercent': 85,
    'hardDiskGiB': 10,
    'hardSwapPercent': 95,
    'maxWorkers': 6,
    'maxSessionsMachine': 12,
    'maxWorktrees': 15,
    'memoryPressureLevel': 3,
    'swapPercent': 80,
    'diskFloorGiB': 10,
    'idleHours': 2,
}
GIB = 1024**3
DEAD = {'exited', 'terminated', 'killed'}
OVERRIDE_MAX_MINUTES = 240


class HoldListError(ValueError):
    """A project's capacity.holdWorktrees cannot be read; nothing in that project may be pruned, archived or ended."""


class Unavailable(Exception):
    """AO or a project could not be read."""


def ao_data():
    return Path(os.environ.get('AO_DATA_DIR') or Path.home() / '.ao/data')


def ao_json(*args):
    try:
        result = subprocess.run([os.environ.get('AO', 'ao'), *args, '--json'], text=True, capture_output=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Unavailable(f'ao {" ".join(args)}: {error}') from error
    if result.returncode:
        raise Unavailable(f'ao {" ".join(args)} failed ({result.returncode}): {(result.stderr or result.stdout).strip()[:300]}')
    try:
        return json.loads(result.stdout)
    except ValueError as error:
        raise Unavailable(f'ao {" ".join(args)} printed no JSON') from error


def sysctl(name):
    try:
        result = subprocess.run(
            [os.environ.get('CAPACITY_SYSCTL', 'sysctl'), '-n', name], text=True, capture_output=True, timeout=5, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return result.stdout.strip() if result.returncode == 0 else ''


def memory_pressure():
    """macOS memory pressure level (1 normal, 2 warning, 4 critical), None when unknown."""
    value = sysctl('kern.memorystatus_vm_pressure_level')
    return int(value) if value.isdigit() else None


def _megabytes(text, key):
    found = re.search(rf'{key} = ([0-9.]+)([KMG])', text)
    if not found:
        return None
    return float(found.group(1)) * {'K': 1 / 1024, 'M': 1, 'G': 1024}[found.group(2)]


def swap():
    """(used MiB, total MiB) from vm.swapusage, None when unknown."""
    text = sysctl('vm.swapusage')
    used, total = _megabytes(text, 'used'), _megabytes(text, 'total')
    return None if used is None or total is None else (used, total)


def swap_percent():
    found = swap()
    if not found:
        return None
    used, total = found
    return 0.0 if total <= 0 else 100 * used / total


def disk_free():
    """(free bytes, path measured): the space `df` says a user can still write there (APFS purgeable space not counted)."""
    path = os.environ.get('CAPACITY_DISK_PATH') or str(Path.home())
    try:
        result = subprocess.run([os.environ.get('CAPACITY_DF', 'df'), '-k', path], text=True, capture_output=True, timeout=10, check=False)
        return int(result.stdout.splitlines()[-1].split()[3]) * 1024, path
    except (OSError, subprocess.TimeoutExpired, IndexError, ValueError):
        return shutil.disk_usage(path).free, path


def measure():
    free, path = disk_free()
    return {'pressure': memory_pressure(), 'swapPercent': swap_percent(), 'swap': swap(), 'diskFree': free, 'diskPath': path}


def project_path(project_id):
    return ao_json('project', 'get', project_id)['project']['path']


def preview_patterns():
    """The previewServers patterns of every AO project's ship.json (CAPACITY_PREVIEW_PATTERNS, one per line, replaces them)."""
    given = os.environ.get('CAPACITY_PREVIEW_PATTERNS')
    if given is not None:
        return [line for line in given.splitlines() if line.strip()]
    try:
        projects = ao_json('project', 'ls').get('projects') or []
    except Unavailable:
        return []
    found = set()
    for project in projects:
        try:
            config = json.loads((Path(project_path(project['id'])) / 'ship.json').read_text()).get('capacity') or {}
        except (Unavailable, KeyError, OSError, ValueError):
            continue
        found.update(p for p in config.get('previewServers') or [] if isinstance(p, str) and p)
    return sorted(found)


def leftover_previews(procs, patterns):
    """Preview servers whose starter is gone: the command matches a pattern and the parent is launchd (pid 1), so the gate, capture or
    test run that started it has exited. Each proc is a dict with at least pid, ppid and command. A bad pattern is skipped."""
    compiled = []
    for pattern in patterns:
        try:
            compiled.append(re.compile(pattern))
        except re.error:
            continue
    return [p for p in procs if p.get('ppid') == 1 and any(rx.search(p.get('command', '')) for rx in compiled)]


def worktrees(project_id):
    """The session worktree folders AO keeps for a project (its orchestrator's folder not counted)."""
    root = ao_data() / 'worktrees' / project_id
    if not root.is_dir():
        return []
    return sorted(p.name for p in root.iterdir() if p.is_dir() and p.name != 'orchestrator')


def capacity_config(ship_json_text):
    """The `capacity` object of a ship.json text, {} when absent. Raises ValueError for a value that is not a non-negative number."""
    config = json.loads(ship_json_text or '{}').get('capacity') or {}
    for key, value in config.items():
        if key in DEFAULTS and (isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0):
            raise ValueError(f'ship.json capacity.{key} must be a non-negative number, got {value!r}')
    return config


def limits(project_id=None):
    """DEFAULTS overlaid with the project's ship.json capacity object."""
    found = dict(DEFAULTS)
    if project_id:
        ship = Path(project_path(project_id)) / 'ship.json'
        found.update({k: v for k, v in capacity_config(ship.read_text() if ship.exists() else '').items() if k in DEFAULTS})
    return found


def holds(project_id):
    """{session id or absolute path: reason} from the project's ship.json `capacity.holdWorktrees`: worktrees nothing may prune,
    archive or end. An entry is a session id, a path, or {"id" or "path": ..., "reason": ...}. Raises ValueError when the list
    cannot be read, so a caller refuses to act on that project rather than act without it."""
    ship = Path(project_path(project_id)) / 'ship.json'
    try:
        config = json.loads(ship.read_text()).get('capacity') or {} if ship.exists() else {}
    except (OSError, ValueError) as error:
        raise HoldListError(f'{ship} cannot be read: {error}') from error
    entries = config.get('holdWorktrees') or []
    if not isinstance(entries, list):
        raise HoldListError(f'{ship} capacity.holdWorktrees must be a list')
    found = {}
    for entry in entries:
        if isinstance(entry, str) and entry:
            found[entry] = 'held in ship.json'
        elif isinstance(entry, dict) and (entry.get('id') or entry.get('path')):
            found[entry.get('id') or entry.get('path')] = entry.get('reason') or 'held in ship.json'
        else:
            raise HoldListError(f'{ship} capacity.holdWorktrees has an entry that names no session or path: {entry!r}')
    return found


def held(session_id, tree, hold):
    """The reason `session_id` (worktree `tree`) is held, or None. A path entry matches the worktree folder, resolved."""
    if session_id in hold:
        return hold[session_id]
    target = str(Path(tree).resolve()) if tree else None
    return next((reason for key, reason in hold.items() if target and key.startswith('/') and str(Path(key).resolve()) == target), None)


def hold_lookup():
    """A function giving the reason a session is held (its project's capacity.holdWorktrees), or None. A project whose hold list
    cannot be read holds every one of its sessions: nothing there is known to be safe to end. Each project is read once."""
    cache = {}

    def reason(session):
        project_id = session.get('projectId')
        if not project_id:
            return None
        if project_id not in cache:
            try:
                cache[project_id] = holds(project_id)
            except (Unavailable, ValueError) as error:
                cache[project_id] = error
        hold = cache[project_id]
        if isinstance(hold, Exception):
            return f'the hold list of {project_id} cannot be read: {hold}'
        return held(session['id'], ao_data() / 'worktrees' / project_id / session['id'], hold)

    return reason


def limits_or_default(project_id):
    """limits(project_id), or the defaults when the project or its ship.json cannot be read."""
    try:
        return limits(project_id)
    except (Unavailable, ValueError, OSError):
        return dict(DEFAULTS)


def parse_time(text):
    try:
        return datetime.datetime.fromisoformat(text or '')
    except ValueError:
        return None


def now():
    fixed = os.environ.get('CAPACITY_NOW')
    return parse_time(fixed) if fixed else datetime.datetime.now(datetime.UTC)


def live_sessions(project_id=None):
    """Sessions with a live process tree (ao session top), orchestrators included."""
    args = ['session', 'top', '--all'] + (['--project', project_id] if project_id else [])
    return [s for s in ao_json(*args).get('data', []) if s.get('rssBytes') and not s.get('isTerminated')]


def is_dead(session):
    return bool(session.get('isTerminated')) or session.get('status') in DEAD


def live_workers(sessions):
    return [s for s in sessions if s.get('kind', s.get('role')) == 'worker' and not is_dead(s)]


def open_prs(session):
    return [pr for pr in session.get('prs') or [] if (pr.get('state') or 'open') not in ('merged', 'closed')]


def activity_state(session):
    """The activity state: `ao session top` gives {'state': ...}, `ao session ls` a plain string."""
    activity = session.get('activity')
    return activity.get('state') if isinstance(activity, dict) else activity


def idle_hours(session, at=None):
    activity = session.get('activity') if isinstance(session.get('activity'), dict) else {}
    last = parse_time(activity.get('lastActivityAt') or session.get('lastActivityAt'))
    return None if last is None else ((at or now()) - last).total_seconds() / 3600


def retirement_block(session, idle_limit, at=None):
    """Why a live worker may not be retired by the idle rule, or None when it may."""
    if session.get('kind', session.get('role')) != 'worker':
        return 'not a worker'
    state = activity_state(session)
    if state != 'idle':
        return f'activity is {state}'
    hours = idle_hours(session, at)
    branch = session.get('branchState')
    if not isinstance(branch, dict) or branch.get('unpushed') is None:
        return 'push state unknown'
    if branch['unpushed']:
        return f'{branch["unpushed"]} commits not pushed'
    if open_prs(session):
        return 'open PR ' + ', '.join(f'#{pr.get("number")}' for pr in open_prs(session))
    if hours is None or hours < idle_limit:
        return f'idle {hours or 0:.1f} h, under {idle_limit} h'
    return None


def retire_candidates(sessions, idle_limit, at=None):
    """Cheapest first: exited sessions whose processes still hold memory (no work at stake), then idle workers the idle rule
    archives, then idle workers with everything pushed and no open PR that are under the idle limit (the owner's call), each
    tier largest first. [(session, why)]"""
    orphans = [(s, 'exited, processes still running: bin/reap-orphans') for s in sessions if is_dead(s)]
    idle, recent = [], []
    for s in sessions:
        if is_dead(s):
            continue
        block = retirement_block(s, idle_limit, at)
        if block is None:
            idle.append((s, f'idle {idle_hours(s, at):.1f} h, all pushed, no open PR: bin/retire-idle'))
        elif block.startswith('idle '):
            recent.append((s, f'{block}, all pushed, no open PR: the owner may retire it'))

    def size(pair):
        return -(pair[0].get('rssBytes') or 0)

    return sorted(orphans, key=size) + sorted(idle, key=size) + sorted(recent, key=size)


def human(count):
    for unit in ('B', 'K', 'M', 'G', 'T'):
        if count < 1024 or unit == 'T':
            return f'{count:.0f}{unit}' if unit in ('B', 'K') else f'{count:.1f}{unit}'
        count /= 1024
    return str(count)


def override_path():
    return ao_data() / 'capacity-override.json'


def active_override(at=None):
    """The owner's override record while it lasts, else None."""
    try:
        record = json.loads(override_path().read_text())
    except (OSError, ValueError):
        return None
    until = parse_time(record.get('until'))
    return record if until and until > (at or now()) else None
