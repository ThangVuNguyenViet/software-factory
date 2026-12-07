"""`dispatch doctor`, machine by machine (#606): reachable, tools present, auth, repos cloned. One ssh call per machine, so a
Windows machine (ssh lands in WSL Ubuntu) is checked the same way as brother-vm. No model call."""
from __future__ import annotations

import json
import shlex
import subprocess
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
    remote = f'{{ {script(machine.wt_cap)}; }} </dev/null; python3 - {shlex.quote(STATE)} {shlex.quote(json.dumps(list(fixed)))}'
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


def watch(config, state, skip=(), now=None) -> list:
    """STUB(sf#801)"""
    return []
