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

  messages.jsonl        append-only: each line a message for a worker or the coordinator ({"at", "to", "message", "by"}) that the
                        coordinator delivers; the merge button, the merge poller and the merge reaction write them (tell()).
  A start request of step `agent` is one short agent the merge button asks for (a merge conflict): key `agent:<name>`, with its
  `project`, `checkout` and `prompt`. It takes none of the loop's room.

The same adapters serve the scripts outside the loop (sf#212): the Merge button and the merge poller start the conflict agent
(start_agent) and tell the worker (tell, close_out); bin/ship asks for the one code review (review_*), posts the page to the worker's
thread (post_page) and merges the old way (merge_pr); the machine scripts list the sessions they may end (keeps_sessions, listing).
current() is the harness in use for them, read without PyYAML; here() is the harness of the session a worker runs in, else current().
A harness that cannot take the call records it (<ledger>/loop/held.jsonl for none) and says so; nothing is silently dropped.

  python3 loop/scripts/harness.py which                    the harness in use and where that was set
  python3 loop/scripts/harness.py pending                  the start requests not done yet, as JSON
  python3 loop/scripts/harness.py mark <key> started|done  the coordinator's answer for one request
  python3 loop/scripts/harness.py messages                 the messages for the coordinator to deliver, as JSON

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
USAGE = 'usage: harness.py which | pending | mark <key> started|done | messages'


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
        return NoHarness(unreachable=str(unknown).removeprefix('loop: '), folder=state_dir(env))
    options = {**((spec.get('harness') or {}).get(name) or {}), **settings}
    if name in ('claude-project', 'none') and env is not None:
        options.setdefault('folder', state_dir(env))
    return {'ao': Ao, 'claude-project': ClaudeProject, 'none': NoHarness}[name](**options)


def light_spec():
    """loop.yaml for a script outside the loop. The Merge button and the merge poller run under macOS's /usr/bin/python3, which has no
    PyYAML: then only `harness.use` is read, so the harness the owner chose still holds."""
    try:
        return spec_or_loaded(None)
    except ImportError:
        pass
    try:
        text = (ROOT / 'loop/loop.yaml').read_text()
    except OSError:
        return {}
    found = re.search(r'^harness:[ \t]*(?:#.*)?\n(?:[ \t]*(?:#.*)?\n)*[ \t]+use:[ \t]*([\w-]+)', text, re.M)
    return {'harness': {'use': found.group(1)}} if found else {}


def current(env=None):
    """The adapter in use for the merge, ship and machine scripts. Never raises: a name that is no harness is a NoHarness saying why."""
    return chosen(light_spec(), env)


def here(env=None):
    """The adapter of the session this process runs in (a worker's own harness, from its environment), else current()."""
    env = os.environ if env is None else env
    if Ao.session_of(env):
        return Ao(session=Ao.session_of(env))
    return current(env)


def append_line(path, entry):
    """Appends one JSON line under a lock. Unreachable when it cannot be written."""
    try:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, 'a') as out:
            fcntl.flock(out, fcntl.LOCK_EX)
            out.write(json.dumps(entry) + '\n')
    except OSError as failed:
        raise Unreachable(f'could not write {path} ({failed})') from None
    return str(path)


def read_lines(path):
    try:
        text = Path(path).read_text()
    except OSError:
        return []
    found = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            found.append(entry)
    return found


def sdlc_projects(root=ROOT):
    """{owner/name: project} for every repository sdlc/sdlc.json lists: the repositories a harness without its own project list watches."""
    try:
        repos = json.loads((root / 'sdlc/sdlc.json').read_text()).get('repos') or []
    except (OSError, ValueError):
        return {}
    return {r['slug']: r['slug'].split('/')[-1] for r in repos if r.get('slug')}


class Recorder:
    """What a harness that runs no session on this Mac does with the calls of the merge, ship and machine scripts: a message or a start
    is written to a file (`deliver` says whether someone reads it), nothing is reviewed or merged through it, and no session is listed."""

    keeps_sessions = False
    reviewer = False
    session = None
    delivered = False  # whether a coordinator reads what is recorded (claude-project) or it only waits for the owner (none)

    @property
    def outbox(self):
        return self.folder / ('messages.jsonl' if self.delivered else 'held.jsonl')

    def tell(self, message, to, who='worker', by='script', every=None, skip=()):
        """Records the message for `to` ({repo, pr, branch, session, project}); one delivery line, never silence."""
        path = append_line(self.outbox, {'at': now(), 'kind': 'message', 'to': {**to, 'who': who}, 'message': message, 'by': by})
        how = 'queued for the coordinator' if self.delivered else f'recorded: the {self.name} harness delivers nothing'
        return [{'session': to.get('session'), 'ok': self.delivered, 'how': how, 'recorded': path}]

    def close_out(self, repo, pr, branch, message):
        """The merged PR's worker is told through the record; no session is ended here."""
        return {'sessions': [], 'recorded': self.tell(message, {'repo': repo, 'pr': int(pr), 'branch': branch}, by='merge reaction')}

    def projects(self):
        return sdlc_projects()

    def listing(self, every=False):
        return []

    def review_state(self, pr_url, sha, session=None):
        return 'none'

    def merge_pr(self, number, url, sha):
        raise Unreachable(f'the {self.name} harness merges nothing; the owner merges with `ship merge <pr> --commit SHA` or the Merge button')

    def post_page(self, page, note):
        print(f'ship: the {self.name} harness has no worker thread to post the page to; it is at {page}', file=sys.stderr)
        return None


# --- ao -----------------------------------------------------------------------------------------------------------------------

# The AO CLI: LOOP_AO, then `ao` on PATH, then the app's copy, which a launchd PATH lacks.
AO_APP = '/Applications/Agent Orchestrator.app/Contents/Resources/daemon/ao'
# How a loop-started session is named: `propose <lane>` for a lane, the ticket's label for a ticket (loop.label).
PROPOSE_NAME = re.compile(r'^propose ([\w-]+)$')
ELIGIBILITY_NAME = 'ticket loop eligibility answers'


def ao_command():
    """The AO CLI: LOOP_AO, SHIP_AO or MERGE_BUTTON_AO (the overrides the loop, bin/ship and the Merge button knew), then `ao` on PATH,
    then the app's copy."""
    env = os.environ
    return env.get('LOOP_AO') or env.get('SHIP_AO') or env.get('MERGE_BUTTON_AO') or shutil.which('ao') or AO_APP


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
    keeps_sessions = True
    reviewer = True
    # The session states that can take a message.
    LIVE = ('working', 'idle', 'needs_input', 'stuck', 'waiting', 'blocked')

    def __init__(self, agent=None, sessions=None, spawn=None, capacity=None, queue=None, binary=None, session=None):
        self.agent = agent
        self.sessions = sessions
        self.binary = binary
        self.session = session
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

    # The merge, ship and machine scripts (sf#212). Each binary override the scripts knew still works: MERGE_BUTTON_AO, SHIP_AO, AO.

    @staticmethod
    def session_of(env):
        return env.get('AO_SESSION_ID') or None

    def call(self, *args, timeout=60, stdin=None):
        """One `ao` call; a missing or stuck binary is an exit 127 or 1, never a crash."""
        command = [self.binary or ao_command(), *args]
        try:
            return subprocess.run(command, input=stdin, text=True, capture_output=True, timeout=timeout, check=False)
        except FileNotFoundError as missing:
            return subprocess.CompletedProcess(command, 127, '', str(missing))
        except (OSError, subprocess.TimeoutExpired) as failed:
            return subprocess.CompletedProcess(command, 1, '', str(failed))

    def json_call(self, *args, timeout=60):
        done = self.call(*args, timeout=timeout)
        try:
            return json.loads(done.stdout) if done.returncode == 0 else None
        except ValueError:
            return None

    def listing(self, every=False):
        """Every session (`ao session ls --json`, `--all` with orchestrators), or None when AO cannot be read."""
        data = self.json_call('session', 'ls', *(['--all'] if every else []), '--json')
        return None if data is None else data.get('data', [])

    def projects(self):
        """{owner/name: project id} for every registered project on GitHub."""
        data = self.json_call('project', 'ls', '--json') or {}
        found = {}
        for project in [p['id'] for p in data.get('projects', []) if p.get('id')]:
            body = (self.json_call('project', 'get', project, '--json') or {}).get('project') or {}
            repo = github_slug((body.get('config') or {}).get('canonicalRepoURL')) or github_slug(body.get('repo'))
            if repo:
                found[repo] = project
        return found

    def send(self, session, message):
        said = self.call('send', '--session', session, '--message', message)
        return {
            'session': session,
            'ok': said.returncode == 0,
            **({'error': (said.stderr or said.stdout).strip()[-200:]} if said.returncode else {}),
        }

    @classmethod
    def live(cls, session):
        return not session.get('isTerminated') and session.get('status') in cls.LIVE

    @classmethod
    def owner_of(cls, every, project, pr, branch):
        """The live worker of `project` that owns PR `pr` (AO's PR list), else the one on its branch; None when there is none."""
        workers = [s for s in every or [] if s.get('role') != 'orchestrator' and s.get('projectId') == project and cls.live(s)]
        for session in workers:
            if any(p.get('number') == int(pr) for p in session.get('prs') or []):
                return session['id']
        for session in workers:
            own = session.get('branch') or ''
            if own and (branch == own or branch.startswith((own.removesuffix('/root') + '/', own + '-'))):
                return session['id']
        return None

    @staticmethod
    def orchestrator_of(every, project):
        for session in every or []:
            if session.get('role') == 'orchestrator' and session.get('projectId') == project and not session.get('isTerminated'):
                return session['id']
        return None

    def tell(self, message, to, who='worker', by='script', every=None, skip=()):
        """Sends `message`: `who` is `session` (to['session']), `worker` (the PR's live worker), `worker+coordinator` (both) or
        `worker|coordinator` (the worker, else the project's orchestrator). Returns one line per delivery."""
        if who == 'session':
            return [self.send(to['session'], message)] if to.get('session') else []
        every = self.listing(every=True) if every is None else every
        worker = self.owner_of(every, to.get('project'), to['pr'], to.get('branch') or '')
        coordinator = self.orchestrator_of(every, to.get('project'))
        targets = []
        if worker and worker not in skip:
            targets.append((worker, 'worker'))
        if who == 'worker+coordinator' and coordinator:
            targets.append((coordinator, 'orchestrator'))
        if who == 'worker|coordinator' and not worker and coordinator:
            targets.append((coordinator, 'orchestrator'))
        return [{**self.send(session, message), 'how': how} for session, how in targets]

    @staticmethod
    def close_how(session, pr):
        """`kill` when the session is idle or exited and owns no other PR, else `tell`, so a session still at work, waiting on the owner,
        or holding another PR is never cut off."""
        others = [p.get('number') for p in session.get('prs') or [] if p.get('number') != int(pr)]
        return 'kill' if session.get('activity') in ('idle', 'exited') and not others else 'tell'

    def close_out(self, repo, pr, branch, message):
        """Closes out the live sessions on the merged branch: ends an idle one, tells one still at work."""
        listed = self.listing()
        if listed is None:
            return {'sessions': [], 'sessions_error': 'could not read the sessions'}
        done = []
        for session in [s for s in listed if s.get('branch') == branch and not s.get('isTerminated')]:
            how = self.close_how(session, pr)
            ended = self.call('session', 'kill', session['id']) if how == 'kill' else self.call('send', '--session', session['id'], '--message', message)
            done.append({'id': session['id'], 'how': how, 'ok': ended.returncode == 0})
        return {'sessions': done}

    def start_agent(self, project, name, prompt, checkout=None):
        """One short agent (`ao spawn`): {'ok', 'detail', 'session'}."""
        done = self.call('spawn', '--project', project, '--name', name, '--prompt', prompt, timeout=120)
        said = (done.stdout or done.stderr or '').strip()
        session = next(iter(re.findall(r'\b[a-z][\w.-]*-\d+\b', said)), None) if done.returncode == 0 else None
        return {'ok': done.returncode == 0, 'detail': said[-300:], 'session': session}

    def reviews(self, session=None):
        data = self.json_call('review', 'ls', *([session] if session else []), '--json') or {}
        return data.get('reviews', [])

    def review_state(self, pr_url, sha, session=None):
        """AO's own review of exactly this head: up_to_date, changes_requested, running, needs_review, ineligible, or none."""
        for review in self.reviews(session):
            if review.get('prUrl') == pr_url and review.get('targetSha') == sha:
                return review.get('status') or 'none'
        return 'none'

    def review_missing(self):
        """Why the reviewer cannot run on this machine (its tool is missing), or None."""
        binary = self.binary or ao_command()
        return None if shutil.which(binary) else f'no `{binary}` on this machine'

    def review_run(self, pr_url, head):
        """The latest run on exactly this head of this PR, or None."""
        for entry in self.reviews():
            run = entry.get('latestRun') or {}
            if entry.get('prUrl') == pr_url and run.get('targetSha') == head and run.get('status') != 'cancelled':
                return run
        return None

    def review_trigger(self, pr_url, effort):
        """(exit code, what it said, whether it refused a head it already has)."""
        done = self.call('review', 'trigger', '--pr', pr_url, '--effort', effort)
        said = (done.stdout + done.stderr).strip()
        return done.returncode, said, done.returncode != 0 and 'already' in said

    def merge_pr(self, number, url, sha):
        """The old merge path: AO rechecks merge readiness and refuses a head that moved. (exit code, output)."""
        done = self.call('pr', 'merge', str(number), '--url', url, '--expected-head-sha', sha, timeout=600)
        return done.returncode, (done.stdout + done.stderr).strip()

    def post_page(self, page, note):
        """Registers the page and posts it to the worker's thread; the time it was posted, or None."""
        if not self.session:
            print('ship: no worker session, so the page goes to no thread', file=sys.stderr)
            return None
        self.call('artifact', 'add', str(page))
        done = self.call('report', '--checkpoint', '--artifact', str(page), '--note', note)
        if done.returncode:
            print(f'ship: posting the page failed: {(done.stderr or done.stdout).strip()}', file=sys.stderr)
            return None
        return now()

    def end_session(self, session_id):
        return self.call('session', 'kill', session_id, timeout=600)

    def reclaim(self, project=None):
        """Reclaims terminated sessions' workspaces, answered yes on stdin."""
        return self.call('session', 'cleanup', *(['--project', project] if project else []), stdin='yes\n', timeout=600)


def github_slug(url):
    """owner/name of a GitHub remote, SSH or HTTPS; None for anything else."""
    url = (url or '').strip()
    for prefix in ('git@github.com:', 'https://github.com/', 'ssh://git@github.com/'):
        if url.startswith(prefix):
            return url[len(prefix) :].rstrip('/').removesuffix('.git')
    return None


# Where a harness keeps its sessions' worktrees: a worktree there is the harness's own, never removed by the merge or sweep scripts,
# whichever harness is in use now (a Mac that switched harness still holds the old one's worktrees).
def worktree_roots(env=None):
    env = os.environ if env is None else env
    return [Path(env.get('AO_DATA_DIR') or Path.home() / '.ao/data') / 'worktrees']


def managed_by(path, env=None):
    """Why a harness owns the worktree at `path` (its session's end removes it), or None."""
    path = Path(path).resolve()
    for root in worktree_roots(env):
        if path.is_relative_to(root.resolve()) or path.is_relative_to(root):
            return 'AO manages it and removes it when its session ends'
    return None


def harness_worktrees(project_id, env=None):
    """The session worktree folders a harness keeps for `project_id` (the orchestrator's not counted), or None when none keeps any."""
    found = None
    for root in worktree_roots(env):
        folder = root / project_id
        if folder.is_dir():
            found = (found or []) + sorted(str(p) for p in folder.iterdir() if p.is_dir() and not p.name.endswith('-orchestrator'))
    return found


# --- claude-project -------------------------------------------------------------------------------------------------------------


class ClaudeProject(Recorder):
    """A Claude Code Project's coordinator starts each thread; the loop only writes the start queue (see the module docstring)."""

    name = 'claude-project'
    delivered = True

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

    def start_agent(self, project, name, prompt, checkout=None):
        """One short agent as a start request of step `agent`, which the coordinator opens as a thread."""
        entry = {'key': f'agent:{name}', 'state': 'requested', 'by': 'merge-button', 'at': now(), 'step': 'agent', 'name': name}
        entry.update({'project': project, 'checkout': str(checkout or ROOT), 'prompt': prompt})
        self.append(entry)
        return {'ok': True, 'detail': f'requested in {self.requests}', 'session': None}

    def messages(self):
        return read_lines(self.folder / 'messages.jsonl')

    def mark(self, key, state):
        if state not in ('started', 'done'):
            raise SystemExit(f'harness: a request is marked started or done, not {state!r}')
        if key not in {entry['key'] for entry in self.lines()}:
            raise SystemExit(f'harness: no start request {key!r} in {self.requests}')
        self.append({'key': key, 'state': state, 'at': now()})


# --- none -----------------------------------------------------------------------------------------------------------------------


class NoHarness(Recorder):
    """Propose only: nothing runs and nothing starts. What the merge scripts would have asked a harness is recorded in held.jsonl."""

    name = 'none'

    def __init__(self, unreachable=None, folder=None):
        self.unreachable = unreachable  # set when the harness named is unknown, so the loop says why it only proposes
        self.folder = Path(folder) if folder else state_dir()

    def start_agent(self, project, name, prompt, checkout=None):
        """Nothing starts: the agent's task is recorded, and the caller says so."""
        path = append_line(self.outbox, {'at': now(), 'kind': 'agent', 'project': project, 'name': name, 'checkout': str(checkout or ROOT), 'prompt': prompt})
        return {'ok': False, 'detail': f'no harness starts agents here ({self.unreachable or "harness none"}); recorded in {path}', 'session': None}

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
    elif args[:1] == ['messages']:
        print(json.dumps(ClaudeProject().messages(), indent=2))
    else:
        raise SystemExit(USAGE)
    return 0


if __name__ == '__main__':
    from run_loop import with_yaml

    with_yaml(__file__)
    sys.exit(main())
