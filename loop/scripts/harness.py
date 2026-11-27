#!/usr/bin/env python3
"""Who starts the work the ticket loop hands out: Pane (sf#353). One adapter, and it calls only `runpane`.

  start a ticket        runpane profiles launch <profile> --prompt <text> --repo <checkout> [--session <caller's>] --yes --json,
                        then runpane sessions associate --session <its Session> --pane <its Pane> (every worker joins a Session)
  what runs now         runpane profiles runs --json   (a run's prompt starts with `Ticket: <repo>#<n>` or `Lane: <lane>`)
  tell a run's agent    runpane agents send --pane <id> --text <message> --yes
  show a page           runpane panels open --file <page> --yes

Pane's load gate holds a start while the Mac is busy and answers `machine_busy`: that start is a wait (not started, not failed) and the
next event tries it again. A call Pane cannot take is recorded in <ledger>/loop/held.jsonl and said, never dropped. Pane unreachable
never stops a merge event or the proposal: launch.py starts nothing, says so in one line, and the run goes on as propose-only.
The profile is loop.yaml `harness.pane.profile` (default sf-ticket); SF_RUNPANE replaces the runpane binary (the tests use it).
"""

import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / 'pane'))
import pi_only  # noqa: E402  every worker is Pi (person, 2026-11-26, sf#415): a start naming another CLI is refused
import proposals  # noqa: E402  the approval guard: no run starts without the person's recorded approval (owner, 2026-11-26)

LIVE = ('running', 'asking', 'paused')
KEY = re.compile(r'^(?:Ticket: (\S+#\d+)|Lane: ([\w-]+))', re.M)


class Unreachable(Exception):
    """Pane cannot be read or cannot start anything right now."""


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def state_dir(env=None):
    env = os.environ if env is None else env
    return Path(env.get('SHIP_LEDGER_DIR') or Path.home() / '.dsh/state/ship-ledger') / 'loop'


def github_slug(url):
    """owner/name of a GitHub remote, SSH or HTTPS; None for anything else."""
    url = (url or '').strip()
    for prefix in ('git@github.com:', 'https://github.com/', 'ssh://git@github.com/'):
        if url.startswith(prefix):
            return url[len(prefix) :].rstrip('/').removesuffix('.git')
    return None


def sdlc_projects(root=ROOT):
    """{owner/name: project} for every repository sdlc/sdlc.json lists: the repositories the merge watch reads."""
    try:
        repos = json.loads((root / 'sdlc/sdlc.json').read_text()).get('repos') or []
    except (OSError, ValueError):
        return {}
    return {r['slug']: r['slug'].split('/')[-1] for r in repos if r.get('slug')}


class Pane:
    name = 'pane'
    keeps_sessions = False  # Pane archives its own sessions (`runpane panes archive`); the machine scripts touch none
    reviewer = False  # the code review is the profile's review step
    unreachable = None

    def __init__(self, profile=None, binary=None, folder=None, env=None, joins=None):
        env = os.environ if env is None else env
        self.profile = profile or 'sf-ticket'
        self.binary = binary or env.get('SF_RUNPANE') or 'runpane'
        self.folder = Path(folder) if folder else state_dir(env)
        self.session = env.get('PANE_SESSION_ID') or None
        # The Session a started run joins: `joins` (the queue keeper passes the repo's own Session), else the caller's; none: Pane
        # makes a new one for the launch.
        self.joins = joins or caller_session(env)

    def call(self, *args, timeout=120):
        """One runpane call; a missing or stuck binary is an exit 127 or 1, never a crash. A call that would start a worker on a
        CLI other than pi raises pi_only.NotPi before runpane runs (sf#415)."""
        pi_only.require(args)
        command = [self.binary, *args]
        try:
            return subprocess.run(command, text=True, capture_output=True, timeout=timeout, check=False)
        except FileNotFoundError as missing:
            return subprocess.CompletedProcess(command, 127, '', str(missing))
        except (OSError, subprocess.TimeoutExpired) as failed:
            return subprocess.CompletedProcess(command, 1, '', str(failed))

    def runs(self, strict=False):
        """Pane's live profile runs, or None when Pane cannot be read (Unreachable with `strict`, so nothing starts twice)."""
        done = self.call('profiles', 'runs', '--json')
        try:
            runs = json.loads(done.stdout)['runs'] if done.returncode == 0 else None
        except (ValueError, KeyError, TypeError):
            runs = None
        if runs is None and strict:
            raise Unreachable(f'could not read the Pane runs (runpane profiles runs): {(done.stderr or done.stdout).strip()[-200:]}')
        return None if runs is None else [r for r in runs if r.get('state') in LIVE]

    def running(self, sources=None, every=(), strict=False):
        """The loop's keys Pane runs now: `repo#n` for a ticket, `propose:<lane>` for a lane. None when Pane cannot be read."""
        runs = self.runs(strict)
        found = [KEY.search(r.get('prompt') or '') for r in runs or []]
        keys = [m.group(1) or f'propose:{m.group(2)}' for m in found if m]
        return None if runs is None else list(dict.fromkeys(keys))

    taken = running

    def command(self, prompt, checkout, profile=None):
        session = ['--session', self.joins] if self.joins else []
        launch = ['profiles', 'launch', profile or self.profile, '--prompt', prompt, '--repo', str(checkout or ROOT)]
        return [self.binary, *launch, *session, '--yes', '--json']

    def join(self, done):
        """The started run's Pane associated with the run's Session, so its worker is never in a bare Pane; True when Pane took it."""
        try:
            run = json.loads(done.stdout).get('run') or {}
        except (ValueError, AttributeError):
            return False
        session, pane = run.get('sessionId') or self.joins, run.get('paneId')
        if not session or not pane:
            return False
        return self.call('sessions', 'associate', '--session', session, '--pane', pane, '--json').returncode == 0

    def preview(self, task, name, sources):
        ticket = task.get('ticket') or {}
        checkout = ((sources or {}).get(ticket.get('repo')) or {}).get('checkout')
        return self.command(f'<prompt of {name}>', Path(checkout).expanduser() if checkout else ROOT)

    def start(self, task, name, prompt, sources, owner):
        """(started, detail): the run id on a start, else why not. `machine_busy` is a wait. A task without a recorded approval
        marking it Start (task['approval'], pane/proposals.py) is refused before Pane is asked."""
        from launch import key

        try:
            proposals.require(task.get('approval'), key(task))
        except proposals.NotApproved as why:
            return False, f'not approved: {why}'
        ticket = task.get('ticket') or {}
        checkout = ((sources or {}).get(ticket.get('repo')) or {}).get('checkout')
        head = f'Lane: {task["lane"]}' if task['step'] == 'propose' else f'Ticket: {key(task)}'
        try:
            done = self.call(*self.command(f'{head}\n\n{prompt}', Path(checkout).expanduser() if checkout else ROOT)[1:])
        except pi_only.NotPi as why:
            return False, str(why)
        said = ((done.stderr or '') + (done.stdout or '')).strip()
        if done.returncode and 'machine_busy' in said:
            return (
                False,
                "waiting: Pane's load gate holds new starts while the Mac is busy (machine_busy); the next event starts it: " + said[-300:],
            )
        if done.returncode == 127:
            raise Unreachable(f'could not run runpane ({said})')
        if done.returncode:
            return False, said[-300:]
        self.join(done)
        return True, said[-200:]

    def start_agent(self, project, name, prompt, checkout=None):
        """One short run of the profile (a merge conflict's resolver): {'ok', 'detail', 'session'}."""
        done = self.call(*self.command(prompt, checkout)[1:])
        said = ((done.stdout or '') + (done.stderr or '')).strip()
        try:
            run = json.loads(done.stdout).get('run') or {}
        except ValueError:
            run = {}
        if done.returncode == 0:
            self.join(done)
        return {'ok': done.returncode == 0, 'detail': said[-300:], 'session': run.get('paneId') or run.get('id')}

    def record(self, entry):
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            with open(self.folder / 'held.jsonl', 'a') as out:
                fcntl.flock(out, fcntl.LOCK_EX)
                out.write(json.dumps({'at': now(), **entry}) + '\n')
        except OSError as failed:
            raise Unreachable(f'could not write {self.folder / "held.jsonl"} ({failed})') from None
        return str(self.folder / 'held.jsonl')

    def tell(self, message, to, who='worker', by='script', every=None, skip=()):
        """Sends `message` to the pane in to['session'], else to the live run whose prompt names to['branch']; one delivery line.
        With nobody to tell it is recorded."""
        pane = to.get('session')
        if not pane and to.get('branch'):
            pane = next((r.get('paneId') for r in self.runs() or [] if to['branch'] in (r.get('prompt') or '')), None)
        if not pane:
            return [
                {
                    'session': None,
                    'ok': False,
                    'how': 'no running agent to tell; recorded',
                    'recorded': self.record({'kind': 'message', 'to': to, 'message': message, 'by': by}),
                }
            ]
        done = self.call('agents', 'send', '--pane', pane, '--text', message, '--yes')
        return [
            {
                'session': pane,
                'ok': done.returncode == 0,
                **({'error': (done.stderr or done.stdout).strip()[-200:]} if done.returncode else {}),
            }
        ]

    def close_out(self, repo, pr, branch, message):
        """The merged PR's agent is told; Pane archives the finished Session itself. A message nobody could take is recorded."""
        told = self.tell(message, {'repo': repo, 'pr': int(pr), 'branch': branch}, by='merge reaction')
        sent = [{'id': t['session'], 'how': 'tell', 'ok': t['ok']} for t in told if t.get('session')]
        return {'sessions': sent, **({'recorded': [t for t in told if not t.get('session')]} if len(sent) < len(told) else {})}

    def listing(self, every=False):
        return []

    def projects(self):
        return sdlc_projects()

    def review_state(self, pr_url, sha, session=None):
        return 'none'

    def merge_pr(self, number, url, sha):
        raise Unreachable('Pane merges nothing; the owner merges with `ship merge <pr> --commit SHA`')

    def post_page(self, page, note):
        """Opens the page beside the worker's agent; the time, or None (with no Pane session there is no thread to open it in)."""
        if not self.session:
            print('ship: no worker session, so the page goes to no thread', file=sys.stderr)
            return None
        sys.path.insert(0, str(ROOT / 'pane'))
        import readable  # only HTML opens for the person: a .md is rendered first (pane/readable.py)

        try:
            page = readable.page(page)
        except readable.Unreadable as why:
            print(f'ship: the page was not shown: {why}', file=sys.stderr)
            return None
        done = self.call('panels', 'open', '--file', str(page), '--yes')
        if done.returncode:
            print(f'ship: showing the page failed: {(done.stderr or done.stdout).strip()}', file=sys.stderr)
            return None
        return now()


def caller_session(env=None):
    """The caller's Pane Session (orchestrator, or the Session folder its tab works in), or None: same rule as pane/workers.py."""
    env = os.environ if env is None else env
    found = env.get('PANE_ORCHESTRATION_SESSION_ID') or ''
    if not found and env.get('PANE_SESSION_DIR'):
        name = Path(env['PANE_SESSION_DIR']).name
        found = name if name.startswith('__orchestration_session_') else ''
    return found.strip() or None


def chosen(spec=None, env=None, **settings):
    """The adapter, with loop.yaml's `harness.pane` settings (profile); `settings` override them (the tests pass a binary)."""
    if spec is None:
        from loop import load_spec

        spec = load_spec()
    return Pane(env=env, **{**((spec.get('harness') or {}).get('pane') or {}), **settings})


def current(env=None):
    """The adapter for the merge, ship and machine scripts; no PyYAML needed (they run under macOS's python)."""
    return Pane(env=env)


here = current


def worktree_roots(env=None):
    """Pane keeps its worktrees inside each repository and archives them itself, so no root is the harness's to skip."""
    return []


def managed_by(path, env=None):
    """Why Pane owns the worktree at `path` (`runpane panes archive` removes it), or None."""
    listed = Pane(env=env).call('panes', 'list', '--json')
    try:
        panes = json.loads(listed.stdout)['panes'] if listed.returncode == 0 else []
    except (ValueError, KeyError, TypeError):
        panes = []
    where = Path(path).resolve()
    if any(p.get('worktreePath') and Path(p['worktreePath']).resolve() == where for p in panes):
        return 'Pane manages it and removes it when its Session is archived'
    return None
