"""What this Mac has left, and what each project may keep: shared by bin/machine cleanup, disk-report and prune-worktrees. Reads only.

Starting agents is not here: Pane's load gate holds new agent starts (`machine_busy`) and `runpane panes archive` retires finished work.

Limits come from the `capacity` object of a project's ship.json (its checkout on this Mac), over these defaults:

  maxWorktrees         15  AO worktrees of the project ($AO_DATA_DIR/worktrees/<project>); bin/machine prune-worktrees removes those of
                           exited and terminated sessions
  previewServers       []  regular expressions for the project's preview servers (hackathon: "serve-studio-preview[.]mjs"); one whose
  previewServers       []  regular expressions for the project's preview servers (hackathon: "serve-studio-preview[.]mjs")
  diskFloorGiB         10  bin/machine disk-report alerts below this much free disk
  softDiskGiB, softSwapPercent   25, 85  bin/machine cleanup's soft line: under this free disk or over this swap, clean up
  hardDiskGiB, hardSwapPercent   10, 95  bin/machine cleanup's hard line: the same clean-up, reported as urgent (owner, item 13, 2026-11-13)

Environment: CAPACITY_WORKSPACE (where project checkouts live, default ~/Workspace), CAPACITY_SYSCTL and CAPACITY_DF (the sysctl and df
binaries), CAPACITY_DISK_PATH (the volume to measure, default HOME); AO and AO_DATA_DIR for the AO adapter only.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULTS = {
    'softDiskGiB': 25,
    'softSwapPercent': 85,
    'hardDiskGiB': 10,
    'hardSwapPercent': 95,
    'maxWorktrees': 15,
    'diskFloorGiB': 10,
}
GIB = 1024**3
DEAD = {'exited', 'terminated', 'killed'}


class HoldListError(ValueError):
    """A project's capacity.holdWorktrees cannot be read; nothing in that project may be pruned, archived or ended."""


class Unavailable(Exception):
    """The sessions, AO or a project could not be read."""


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


def workspace():
    return Path(os.environ.get('CAPACITY_WORKSPACE') or Path.home() / 'Workspace')


def project_path(project_id):
    """A project's checkout: ~/Workspace/<id> when it is there, else where AO says (the AO adapter)."""
    here = workspace() / project_id
    if here.is_dir():
        return str(here)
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
    """The session worktree folders a harness keeps for a project (its orchestrator's folder not counted), whichever harness is in
    use now: a worktree on disk takes room whoever made it (loop/scripts/harness.py worktree_roots)."""
    found = []
    for root in harness().worktree_roots():
        folder = root / project_id
        if folder.is_dir():
            found += [p.name for p in folder.iterdir() if p.is_dir() and p.name != 'orchestrator']
    return sorted(found)


def harness():
    """loop/scripts/harness.py, the adapter for each agent harness."""
    scripts = str(Path(__file__).resolve().parent.parent / 'loop' / 'scripts')
    if scripts not in sys.path:
        sys.path.append(scripts)
    import harness as adapters

    return adapters


def no_sessions_here(script, verb):
    """None when the harness in use keeps sessions on this Mac for `script` to list and end (loop/scripts/harness.py keeps_sessions);
    else the one line the script prints instead of touching anything."""
    where = harness().current()
    if where.keeps_sessions:
        return None
    return f'{script}: the {where.name} harness keeps no sessions on this Mac to {verb}; nothing is touched'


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


def is_dead(session):
    return bool(session.get('isTerminated')) or session.get('status') in DEAD


def activity_state(session):
    """The activity state: `ao session top` gives {'state': ...}, `ao session ls` a plain string."""
    activity = session.get('activity')
    return activity.get('state') if isinstance(activity, dict) else activity


def human(count):
    for unit in ('B', 'K', 'M', 'G', 'T'):
        if count < 1024 or unit == 'T':
            return f'{count:.0f}{unit}' if unit in ('B', 'K') else f'{count:.1f}{unit}'
        count /= 1024
    return str(count)
