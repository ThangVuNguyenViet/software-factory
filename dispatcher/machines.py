"""`dispatch doctor`, machine by machine (#606): reachable, tools present, auth, repos cloned. One ssh call per machine, so a
Windows machine (ssh lands in WSL Ubuntu) is checked the same way as brother-vm. No model call."""
from __future__ import annotations

import subprocess
from typing import List, Tuple

from . import health

STATE = '~/.orca/bots/god'     # each machine's state folder: its sweep writes proc-reap.log there (dispatcher/reap.py)
TOOLS = ('git', 'python3', 'rsync', 'node', 'pnpm', 'gh', 'pi', 'orca')


def script(wt_cap) -> str:
    """The shell run on the machine: prints one `missing: ...` line per absent tool, repo or login; nothing when all is there."""
    parts = [f'command -v {t} >/dev/null 2>&1 || echo "missing tool: {t}"' for t in TOOLS]
    parts.append('command -v gh >/dev/null 2>&1 && ! gh auth status >/dev/null 2>&1 && echo "missing auth: gh"')
    parts.append('python3 -c "import yaml" >/dev/null 2>&1 || echo "missing tool: python3 yaml"')
    parts += [f'[ -d {r} ] || echo "missing repo: {r}"' for r in wt_cap]
    return '; '.join(parts)


def check(name: str, machine) -> Tuple[bool, List[str]]:
    """(ok, lines) for one remote machine."""
    try:
        done = subprocess.run(['ssh', '-o', 'BatchMode=yes', '-o', 'ConnectTimeout=8', name, script(machine.wt_cap)], stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as err:
        return False, [f'machine {name}: unreachable ({str(err)[:120]})']
    if done.returncode:
        return False, [f'machine {name}: unreachable ({(done.stderr or done.stdout).strip()[:120] or "ssh exit " + str(done.returncode)})']
    problems = [l.strip() for l in done.stdout.splitlines() if l.startswith('missing')]
    if problems:
        return False, [f'machine {name}: reachable, {p}' for p in problems]
    return True, [f'machine {name}: reachable, tools, auth and repos present']


def report(config, state=None) -> Tuple[bool, List[str]]:
    """Every machine in dispatcher.yaml; local is the one running doctor, so it is listed and not probed."""
    ok, lines = True, []
    for name, machine in config.machines.items():
        if name == 'local':
            lines += ['machine local: this machine', health.line('local', health.probe(state or STATE))]
            continue
        good, got = check(name, machine)
        ok, lines = ok and good, lines + got
    return ok, lines
