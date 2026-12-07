"""`dispatch doctor`, machine by machine (#606): reachable, tools present, auth, repos cloned. One ssh call per machine, so a
Windows machine (ssh lands in WSL Ubuntu) is checked the same way as brother-vm. No model call."""
from __future__ import annotations

import json
import shlex
import subprocess
import time
from pathlib import Path
from typing import List, Optional, Tuple

from . import health

STATE = '~/.orca/bots/god'     # each machine's state folder: its sweep writes proc-reap.log there (dispatcher/reap.py)
HEALTH_SOURCE = (Path(__file__).resolve().parent / 'health.py').read_text()
TOOLS = ('git', 'python3', 'rsync', 'node', 'pnpm', 'gh', 'pi', 'orca')


def script(wt_cap) -> str:
    """The shell run on the machine: prints one `missing: ...` line per absent tool, repo or login; nothing when all is there."""
    parts = [f'command -v {t} >/dev/null 2>&1 || echo "missing tool: {t}"' for t in TOOLS]
    parts.append('command -v gh >/dev/null 2>&1 && ! gh auth status >/dev/null 2>&1 && echo "missing auth: gh"')
    parts.append('python3 -c "import yaml" >/dev/null 2>&1 || echo "missing tool: python3 yaml"')
    parts += [f'[ -d {r} ] || echo "missing repo: {r}"' for r in wt_cap]
    return '; '.join(parts)


def check(name: str, machine, fixed=()) -> Tuple[bool, List[str], Optional[dict]]:
    """(ok, lines, health) for one remote machine: its tools, auth and repos, then its load, swap and sweep (dispatcher/health.py, sent
    on stdin and run there, so it reads that machine's own log). health is None when the machine cannot be reached or cannot run it."""
    remote = f'{{ {script(machine.wt_cap)}; }} </dev/null; {probe_command(fixed)}'
    try:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', name, remote], input=HEALTH_SOURCE,
                              capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as err:
        return False, [f'machine {name}: unreachable ({str(err)[:120]})'], None
    out = done.stdout.splitlines()
    problems = [l.strip() for l in out if l.startswith('missing')]
    got = None
    for l in out:
        if l.startswith('{'):
            try:
                got = json.loads(l)
            except ValueError:
                pass
    if done.returncode and got is None and not problems:
        return False, [f'machine {name}: unreachable ({(done.stderr or done.stdout).strip()[:120] or "ssh exit " + str(done.returncode)})'], None
    lines = [f'machine {name}: reachable, {p}' for p in problems] or [f'machine {name}: reachable, tools, auth and repos present']
    if got is not None:
        lines.append(health.line(name, got))
    else:
        lines.append(f'machine {name}: load, swap and sweep unread ({(done.stderr or "no output").strip()[:120]})')
    return not problems, lines, got


def report(config, state=None) -> Tuple[bool, List[str]]:
    """Every machine in dispatcher.yaml; local is the one running doctor, so it is listed and not probed."""
    ok, lines = True, []
    for name, machine in config.machines.items():
        if name == 'local':
            lines += ['machine local: this machine', health.line('local', health.probe(state or STATE))]
            continue
        good, got, _ = check(name, machine)
        ok, lines = ok and good, lines + got
    return ok, lines


def probe_command(fixed=()) -> str:
    """The shell that runs dispatcher/health.py (on stdin) on the machine."""
    return f'python3 - {shlex.quote(STATE)} {shlex.quote(json.dumps(list(fixed)))}'


def fetch(name: str, fixed=(), state=None) -> Optional[dict]:
    """One machine's health; local is read here, another machine over ssh. None when it cannot be read."""
    if name == 'local':
        return health.probe(state or STATE, fixed)
    try:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', name, probe_command(fixed)], input=HEALTH_SOURCE,
                              capture_output=True, text=True, check=False, timeout=60)
        return json.loads(done.stdout.strip().splitlines()[-1]) if done.returncode == 0 and done.stdout.strip() else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


TOLD = 'leak-told.json'     # in the state folder: the fixes whose leak the owner was already told about


def watch(config, state, skip=(), now=None) -> list:
    """ADR 0035 item 8, run by housekeeping on the Mac: the owner hears nothing while the sweep does its job; for each sweep.fixed entry
    whose kind of process a machine's sweep ended again, started after the fix, one ask on the waiting list, once per fix. The asks made."""
    fixed = list(config.sweep_fixed or ())
    if not fixed:
        return []
    from . import askpage
    state = Path(state)
    found = {}
    for name in config.machines:
        if name in skip:
            continue
        got = fetch(name, fixed, state if name == 'local' else None)
        for row in ((got or {}).get('sweep') or {}).get('again') or ():
            found.setdefault((row['kind'], row['ref']), []).append((name, row))
    try:
        told = set(json.loads((state / TOLD).read_text()))
    except (OSError, ValueError, TypeError):
        told = set()
    made = []
    for (kind, ref), where in found.items():
        key = f'leak:{kind}:{ref}'
        if key in told:
            continue
        on = ', '.join(f'{name} ({row["count"]})' for name, row in where)
        fix = next((f for f in fixed if f['kind'] == kind and f['ref'] == ref), {})
        question = f'{kind} processes leak again after {ref or "their fix"}: file a fix?'
        context = (f'The sweep ends what no open task or waiting page holds (ADR 0035). {ref or "A change"} stopped {kind} processes from '
                   f'being left behind; since then the sweep has ended {kind} processes again that started after the fix, on {on} '
                   f'(the number of processes on each machine). `dispatch doctor` shows what each sweep ended.'
                   + (f'\nFix recorded at {time.strftime("%Y-%m-%d %H:%M", time.localtime(fix["at"]))}.' if fix else '')
                   + '\nRefs: dispatcher.yaml sweep.fixed, <state>/proc-reap.log on each machine')
        ask = askpage.create(state, key, 'leak', question,
                             askpage.options_of([f'File a fix (recommended) | a ticket to find why {kind} leaks again goes to the dispatcher',
                                                 'Seen | nothing more; it comes back only after the next fix is recorded']),
                             context, title=f'{kind} leaks again', extra={'leak_kind': kind, 'leak_ref': ref, 'leak_on': on})
        told.add(key)
        if ask is not None:
            made.append(ask)
    if made:
        (state / TOLD).write_text(json.dumps(sorted(told)))
    return made
