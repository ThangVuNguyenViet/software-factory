"""A machine's health for `dispatch doctor` (ADR 0035 item 8, sf#801): load, swap and what its sweep ended (the sweep's log,
<state>/proc-reap.log, written by dispatcher/reap.py on each machine's timer), and, for each kind of process dispatcher.yaml says was
fixed (`sweep.fixed`), the processes of that kind the sweep ended that started after the fix.

Standard library only and no imports from the dispatcher: the Mac runs this file on another machine as `ssh <machine> python3 - <args>`
with the file on stdin, so it reads that machine's own load, swap and log.

  python3 health.py [<state folder>] [<fixed as JSON: [{kind, ref, at}], at in epoch seconds>]

prints one JSON object (see probe)."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

DAY = 86400
LOG = 'proc-reap.log'
HEAD = re.compile(r'^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d) exit=(-?\d+) ended=(\d+)')
INTERPRETERS = re.compile(r'^(node|nodejs|bun|deno|python[\d.]*|ruby|perl|sh|bash|zsh|dart|java)$')
DONE = ('ended', 'released')        # a dry run's 'would end' is not something the sweep ended


def kind_of(row: dict) -> str:
    """What kind of process a sweep row is, the same for every copy of it: a grill page server, a settled Orca worker, or the program
    (for an interpreter, the program and its script's last two path parts: `node diff-stream/index.mjs`)."""
    if row.get('kind') == 'grill':
        return 'grill-with-ui server'
    if row.get('kind') == 'worker':
        return 'settled worker'
    words = str(row.get('command') or '').split()
    if not words:
        return 'unknown'
    exe = os.path.basename(words[0])
    if INTERPRETERS.match(exe):
        for w in words[1:]:
            if not w.startswith('-'):
                return f'{exe} {"/".join(w.rstrip("/").split("/")[-2:])}'
    return exe


def runs(text: str) -> list:
    """[(epoch, exit code, [rows ended])] for each sweep in the log, oldest first. The log's times are this machine's local time."""
    out = []
    for line in text.splitlines():
        m = HEAD.match(line)
        if m:
            try:
                at = time.mktime(time.strptime(m.group(1), '%Y-%m-%dT%H:%M:%S'))
            except ValueError:
                continue
            out.append((at, int(m.group(2)), []))
        elif out and line.startswith('  {'):
            try:
                row = json.loads(line.strip())
            except ValueError:
                continue
            if row.get('did') in DONE:
                out[-1][2].append(row)
    return out


def sweep(state, fixed=(), now=None) -> dict:
    """{last, exit, runs, ended: {kind: n}, again: [{kind, ref, count, last}]}: the last sweep, the sweeps and what they ended in the last
    24 h, and per fix the processes of its kind that started after it (a row's start is its end time less its age). None when no log."""
    now = now or time.time()
    try:
        text = (Path(state).expanduser() / LOG).read_text()
    except OSError:
        return None
    done = runs(text)
    day = [r for r in done if now - r[0] < DAY]
    ended = {}
    for _, _, rows in day:
        for row in rows:
            ended[kind_of(row)] = ended.get(kind_of(row), 0) + 1
    again = []
    for fix in fixed:
        born = [at - float(row.get('age_hours') or 0) * 3600 for at, _, rows in done for row in rows if fix['kind'] in kind_of(row)]
        late = [b for b in born if b > float(fix['at'])]
        if late:
            again.append({'kind': fix['kind'], 'ref': fix.get('ref', ''), 'count': len(late), 'last': max(late)})
    return {'last': done[-1][0] if done else None, 'exit': done[-1][1] if done else None, 'runs': len(day),
            'ended': dict(sorted(ended.items(), key=lambda kv: (-kv[1], kv[0]))), 'again': again}


def swap():
    """(used MB, total MB) of this machine's swap, or None when it cannot be read."""
    try:
        info = dict(l.split(':', 1) for l in Path('/proc/meminfo').read_text().splitlines() if ':' in l)
        total, free = int(info['SwapTotal'].split()[0]) // 1024, int(info['SwapFree'].split()[0]) // 1024
        return total - free, total
    except (OSError, KeyError, ValueError, IndexError):
        pass
    try:        # the Mac: "total = 2048.00M  used = 1024.50M  free = 1023.50M  (encrypted)"
        text = subprocess.run(['sysctl', '-n', 'vm.swapusage'], capture_output=True, text=True, check=False, timeout=10).stdout
        got = dict(re.findall(r'(total|used) = ([\d.]+)M', text))
        return round(float(got['used'])), round(float(got['total']))
    except (OSError, KeyError, ValueError, subprocess.TimeoutExpired):
        return None


def probe(state='~/.orca/bots/god', fixed=(), now=None) -> dict:
    """{load: [1, 5, 15 min], cores, swap: [used MB, total MB] or None, sweep: see sweep()} of the machine this runs on."""
    try:
        load = [round(x, 2) for x in os.getloadavg()]
    except OSError:
        load = None
    return {'load': load, 'cores': os.cpu_count(), 'swap': swap(), 'sweep': sweep(state, fixed, now)}


def line(name: str, h: dict, now=None) -> str:
    """`machine <name>: load 3.1 2.8 2.5 on 16 cores, swap 7007 of 8191 MB (86%), sweep 4 min ago, 6 runs in 24 h ended 3: ...`"""
    now = now or time.time()
    load = ' '.join(f'{x:g}' for x in h['load']) if h.get('load') else '? ? ?'
    used, total = h['swap'] if h.get('swap') else (0, 0)
    mem = f'swap {used} of {total} MB ({round(100 * used / total)}%)' if total else 'no swap'
    s = h.get('sweep')
    if not s:
        what = 'no sweep has run (no proc-reap.log)'
    elif s['last'] is None:
        what = 'no sweep in its log'
    else:
        failed = f' and failed (exit {s["exit"]})' if s['exit'] else ''
        what = f'sweep {int((now - s["last"]) // 60)} min ago{failed}, {s["runs"]} runs in 24 h '
        what += (f'ended {sum(s["ended"].values())}: ' + ', '.join(f'{k} {n}' for k, n in s['ended'].items())) if s['ended'] else 'ended nothing'
    return f'machine {name}: load {load} on {h.get("cores") or "?"} cores, {mem}, {what}'


if __name__ == '__main__':
    print(json.dumps(probe(sys.argv[1] if len(sys.argv) > 1 else '~/.orca/bots/god', json.loads(sys.argv[2]) if len(sys.argv) > 2 else ())))
