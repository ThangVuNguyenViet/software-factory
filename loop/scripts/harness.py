#!/usr/bin/env python3
"""Who starts the work the ticket loop hands out: one adapter per agent harness, so the loop runs under any of them (owner, 2026-11-15:
"it could support AO, or Claude Code Project, or any kind of harness ... Both must work").

  ao              Agent Orchestrator: `ao spawn --project <p> --issue <n>` starts a worker session; `ao session ls --json` says what runs.
  claude-project  a Claude Code Project: its coordinator starts each thread. The loop writes what can start and each start request to
                  the start queue (below); the coordinator reads it, opens a thread per request and marks it started, then done.
  none            propose only: nothing starts; the proposal stays in plans/reports/loop/needs-review.md and dispatch.json.

The harness is SF_HARNESS, else the one word in <ledger>/loop/harness (this Mac's choice, no PR needed; the merge reaction runs
detached from launchd, so a shell's SF_HARNESS never reaches it), else loop.yaml `harness.use`. <ledger> is SHIP_LEDGER_DIR, default
~/.dsh/state/ship-ledger.

A harness that cannot be reached never stops a merge event or the proposal: launch.py starts nothing, says so in one line, and the run
goes on as propose-only.

The start queue (claude-project), in <ledger>/loop/:
  startable.json        {"at", "harness", "startable": [ticket, ...]}: the proposal of the last loop event, rewritten each event.
  start-requests.jsonl  append-only, one JSON object per line. The loop appends {"key", "state": "requested", "by", "at", "step",
                        "name", "ticket" or "lane", "project", "checkout", "prompt"}; the coordinator appends {"key", "state": "started"}
                        when it opens the thread and {"key", "state": "done"} when the thread ends (`harness.py mark <key> started|done`).
                        A key's last line decides. A requested or started key is never requested again and takes the loop's room; a
                        done key frees it. Only a started key shows as running on the owner's list; a requested one stays proposed.

  python3 loop/scripts/harness.py which                    the harness in use and where that was set
  python3 loop/scripts/harness.py pending                  the start requests not done yet, as JSON
  python3 loop/scripts/harness.py mark <key> started|done  the coordinator's answer for one request

This file is the one place in loop/ that may name a harness or provider (lint/check-ship-provider-neutral.mjs).
"""

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
NAMES = ('ao', 'claude-project', 'none')
USAGE = 'usage: harness.py which | pending | mark <key> started|done'


class Unreachable(Exception):
    """The harness cannot be read or cannot start anything right now."""


class Unknown(SystemExit):
    """The harness named is none of NAMES. The CLI stops on it; the loop proposes only (chosen())."""


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def state_dir(env=None):
    env = os.environ if env is None else env
    return Path(env.get('SHIP_LEDGER_DIR') or Path.home() / '.dsh/state/ship-ledger') / 'loop'


def spec_or_loaded(spec):
    if spec is not None:
        return spec
    from loop import load_spec

    return load_spec()


def which(spec=None, env=None):
    """(name, where it was set): SF_HARNESS, then <ledger>/loop/harness, then loop.yaml `harness.use`, else none."""
    env = os.environ if env is None else env
    wanted = env.get('SF_HARNESS', '').strip()
    if wanted:
        return checked(wanted, 'SF_HARNESS')
    try:
        wanted = (state_dir(env) / 'harness').read_text().strip()
    except OSError:
        wanted = ''
    if wanted:
        return checked(wanted, str(state_dir(env) / 'harness'))
    wanted = (spec_or_loaded(spec).get('harness') or {}).get('use') or 'none'
    return checked(wanted, 'loop.yaml harness.use')


def checked(name, where):
    if name not in NAMES:
        raise Unknown(f'loop: unknown harness {name!r} from {where}; the harnesses are {", ".join(NAMES)}')
    return name, where


def chosen(spec=None, env=None, **settings):
    """The adapter for the harness in use, with loop.yaml's `harness.<name>` settings. `settings` override them (tests pass stubs).
    A name that is no harness never stops the loop: it proposes only, and launch.py says why in one line."""
    spec = spec_or_loaded(spec)
    try:
        name, _ = which(spec, env)
    except Unknown as unknown:
        return NoHarness(unreachable=str(unknown).removeprefix('loop: '))
    options = {**((spec.get('harness') or {}).get(name) or {}), **settings}
    if name == 'claude-project' and env is not None:
        options.setdefault('folder', state_dir(env))
    return {'ao': Ao, 'claude-project': ClaudeProject, 'none': NoHarness}[name](**options)


# --- ao -----------------------------------------------------------------------------------------------------------------------

# The AO CLI: LOOP_AO, then `ao` on PATH, then the app's copy, which a launchd PATH lacks.
AO_APP = '/Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao'
# How a loop-started session is named: `propose <lane>` for a lane, the ticket's label for a ticket (loop.label).
PROPOSE_NAME = re.compile(r'^propose ([\w-]+)$')
ELIGIBILITY_NAME = 'ticket loop eligibility answers'


def ao_command():
    return os.environ.get('LOOP_AO') or shutil.which('ao') or AO_APP


def ao_sessions(root=ROOT, strict=False):
    """Every live AO session (`ao session ls --json`). None when AO cannot be read; `strict` stops the run instead, so nothing is
    started twice because the sessions looked empty."""
    try:
        run = subprocess.run([ao_command(), 'session', 'ls', '--json'], text=True, capture_output=True, cwd=root, timeout=60)
        data = json.loads(run.stdout) if run.returncode == 0 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        data = None
    if data is None:
        if strict:
            raise SystemExit('loop: could not read the AO sessions (`ao session ls --json`); nothing starts')
        return None
    return [s for s in data.get('data', []) if not s.get('isTerminated')]


def project_of(repo, sources):
    """The AO project a ticket's repository works in: the source's `project`, or its name."""
    return (sources.get(repo) or {}).get('project', repo)


def running_sessions(sessions, sources, every=()):
    """The loop's work AO runs now, as `repo#number` for a ticket and `propose:<lane>` for a lane: a live session with the ticket's
    issue in the repository's project, or named after a legacy ticket file or a lane. Other sessions take no room."""
    from loop import label

    repos = {project_of(repo, sources): repo for repo in sources}
    files = {label(t): f'{t["repo"]}#{t["number"]}' for t in every if t.get('source', 'file') == 'file'}
    running = []
    for session in sessions or []:
        name = session.get('displayName') or ''
        lane = PROPOSE_NAME.match(name)
        if session.get('issueId') and session.get('projectId') in repos:
            running.append(f'{repos[session["projectId"]]}#{session["issueId"]}')
        elif lane:
            running.append(f'propose:{lane.group(1)}')
        else:
            running += [key for named, key in files.items() if name.startswith(named + ':')]
    return list(dict.fromkeys(running))


# How long one start waits in the Mac's start queue before the loop reports it as not started (bin/machine capacity wait exits 3).
QUEUE_MAX_WAIT = 600


def through_queue(command):
    """The start, sent through the Mac's start queue (bin/machine capacity wait, sf#197): it runs once the Mac has room, at least the launch
    gap after the start before it, and a launch that fails at once is queued again once. No fixed one-at-a-time."""
    project = command[command.index('--project') + 1]
    return [sys.executable, str(ROOT / 'bin/machine'), 'capacity', 'wait', '--project', project, '--max-wait', str(QUEUE_MAX_WAIT), '--', *command]


class Ao:
    """Each task is one `ao spawn`: AO makes the worktree and runs the worker. Every spawn goes through the Mac's start queue
    (through_queue; `queue` replaces it in tests), and `capacity` is an extra refusal before queueing (tests, or a caller that must not
    wait)."""

    name = 'ao'

    def __init__(self, agent=None, sessions=None, spawn=None, capacity=None, queue=None):
        self.agent = agent
        self.sessions = sessions
        queue = queue or through_queue
        self.spawn = spawn or (lambda command: subprocess.run(queue(command), text=True, capture_output=True, cwd=ROOT))
        self.capacity = capacity or (lambda project: None)

    def taken(self, sources, every=(), strict=False):
        return self.running(sources, every, strict)

    def running(self, sources, every=(), strict=False):
        """The loop's keys AO runs now. None when AO cannot be read; with `strict`, Unreachable instead."""
        sessions = self.sessions
        if sessions is None:
            try:
                sessions = ao_sessions(strict=strict)
            except SystemExit as failed:
                raise Unreachable(str(failed).removeprefix('loop: ').removesuffix('; nothing starts')) from None
        if sessions is None:
            return None
        return running_sessions(sessions, sources, every) + ['eligibility' for s in sessions if s.get('displayName') == ELIGIBILITY_NAME]

    def command(self, task, name, sources):
        """The `ao spawn` for one task, without its prompt. A ticket runs in its repository's AO project with its issue; a lane in its project."""
        if task['step'] == 'start':
            ticket = task['ticket']
            command = [ao_command(), 'spawn', '--project', project_of(ticket['repo'], sources)]
            if ticket.get('source') == 'github':
                command += ['--issue', str(ticket['number'])]
        else:
            command = [ao_command(), 'spawn', '--project', task.get('project') or 'software-factory']
        command += ['--name', name]
        if self.agent:
            command += ['--agent', self.agent]
        return command

    def preview(self, task, name, sources):
        return self.command(task, name, sources)

    def start(self, task, name, prompt, sources, owner):
        """(started, detail): the session line on a start, else why it did not start. Unreachable when `ao` cannot run at all."""
        command = self.command(task, name, sources) + ['--prompt', prompt]
        refused = self.capacity(command[command.index('--project') + 1])
        if refused:
            return False, refused
        try:
            done = self.spawn(command)
        except OSError as failed:
            raise Unreachable(f'could not run `ao spawn` ({failed})') from None
        if done.returncode == 3 and 'start queue' in (done.stderr or ''):
            return False, f'no room on the Mac within {QUEUE_MAX_WAIT} s: ' + done.stderr.strip()[-300:]
        if done.returncode:
            return False, (done.stderr or done.stdout).strip()[-300:]
        return True, done.stdout.strip()[-200:]


# --- claude-project -------------------------------------------------------------------------------------------------------------


class ClaudeProject:
    """A Claude Code Project's coordinator starts each thread; the loop only writes the start queue (see the module docstring)."""

    name = 'claude-project'

    def __init__(self, folder=None):
        self.folder = Path(folder) if folder else state_dir()

    @property
    def requests(self):
        return self.folder / 'start-requests.jsonl'

    def lines(self):
        try:
            text = self.requests.read_text()
        except FileNotFoundError:
            return []
        except OSError as failed:
            raise Unreachable(f'could not read {self.requests} ({failed})') from None
        found = []
        for line in text.splitlines():
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get('key'):
                found.append(entry)
        return found

    def pending(self):
        """Each request not done yet, its lines merged, in the order it was first requested."""
        last = {}
        for entry in self.lines():
            last[entry['key']] = {**last.get(entry['key'], {}), **entry}
        return [entry for entry in last.values() if entry.get('state') in ('requested', 'started')]

    def keys(self, states, strict):
        try:
            return [entry['key'] for entry in self.pending() if entry.get('state') in states]
        except Unreachable:
            if strict:
                raise
            return None

    def running(self, sources=None, every=(), strict=False):
        """What the coordinator has started: the owner's list shows these as running, and keeps a request it has not started on offer."""
        return self.keys(('started',), strict)

    def taken(self, sources=None, every=(), strict=False):
        """Requested or started: launch.py never asks for these again, and they take the loop's room until the coordinator marks them done."""
        return self.keys(('requested', 'started'), strict)

    def append(self, entry):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.requests, 'a') as out:
                fcntl.flock(out, fcntl.LOCK_EX)
                out.write(json.dumps(entry) + '\n')
        except OSError as failed:
            raise Unreachable(f'could not write {self.requests} ({failed})') from None

    def publish_startable(self, proposal):
        """Rewrites startable.json with the last event's proposal, so the coordinator sees what can start without the loop's checkout."""
        target = self.folder / 'startable.json'
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            staged = self.folder / 'startable.json.tmp'
            staged.write_text(json.dumps({'at': now(), 'harness': self.name, 'startable': proposal}, indent=2) + '\n')
            staged.replace(target)
        except OSError as failed:
            raise Unreachable(f'could not write {target} ({failed})') from None
        return str(target)

    def request(self, task, name, sources):
        entry = {'step': task['step'], 'name': name}
        if task['step'] == 'start':
            ticket = task['ticket']
            entry['ticket'] = {k: ticket[k] for k in ('source', 'repo', 'number', 'title', 'stack_on') if k in ticket}
            source = (sources or {}).get(ticket['repo']) or {}
            entry['project'] = source.get('project', ticket['repo'])
            entry['checkout'] = str(Path(source['checkout']).expanduser()) if source.get('checkout') else str(ROOT)
        elif task['step'] == 'propose':
            entry['lane'] = task['lane']
            entry['project'] = task.get('project') or 'software-factory'
        return entry

    def preview(self, task, name, sources):
        return self.request(task, name, sources)

    def start(self, task, name, prompt, sources, owner):
        from launch import key

        entry = {
            'key': key(task),
            'state': 'requested',
            'by': 'owner' if owner else 'loop',
            'at': now(),
            **self.request(task, name, sources),
        }
        self.append({**entry, 'prompt': prompt})
        return True, f'requested in {self.requests}'

    def mark(self, key, state):
        if state not in ('started', 'done'):
            raise SystemExit(f'harness: a request is marked started or done, not {state!r}')
        if key not in {entry['key'] for entry in self.lines()}:
            raise SystemExit(f'harness: no start request {key!r} in {self.requests}')
        self.append({'key': key, 'state': state, 'at': now()})


# --- none -----------------------------------------------------------------------------------------------------------------------


class NoHarness:
    """Propose only: nothing runs and nothing starts."""

    name = 'none'

    def __init__(self, unreachable=None):
        self.unreachable = unreachable  # set when the harness named is unknown, so the loop says why it only proposes

    def running(self, sources=None, every=(), strict=False):
        return []

    taken = running


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] == ['which']:
        name, where = which()
        print(json.dumps({'harness': name, 'from': where}))
    elif args[:1] == ['pending']:
        print(json.dumps(ClaudeProject().pending(), indent=2))
    elif args[:1] == ['mark'] and len(args) == 3:
        ClaudeProject().mark(args[1], args[2])
    else:
        raise SystemExit(USAGE)
    return 0


if __name__ == '__main__':
    from run_loop import with_yaml

    with_yaml(__file__)
    sys.exit(main())
