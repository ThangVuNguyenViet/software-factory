"""The simple core (ADR 0046): a task is its GitHub issue, moved by one function, advance(task, event); a worker's lease ends in one
release(task). Checked by models/factory/Factory.tla (TLC); each model action names the functions below that stand for it.

The issue is the only store. advance writes one `state:<name>` label and a record comment for every change:
    <!-- factory {"kind": "move", "to": "build", "because": "answer:spec"} -->
    <!-- factory {"kind": "lease", "dispatch": "ctx_..", "role": "build", "branch": "factory/app-7", "machine": "local"} -->
    <!-- factory {"kind": "release"} -->         <!-- factory {"kind": "approved", "head": "<sha>"} -->
    <!-- factory {"kind": "pr", "pr": 12, "head": "<sha>"} -->    <!-- factory {"kind": "nudge", "dispatch": "ctx_.."} -->
    <!-- factory {"kind": "item", "item": 361} -->
Workers and the page server add their own records: {"kind": "done", "role": "design"|"build", "pr": 12, "page": "<path>"} and
{"kind": "answer", "gate": "spec"|"change"|"merge"|"back"|"hold", "head": "<sha>", "note": ".."}. A record written before the
task's last move has been acted on; a later one is an event. So a cold restart of the tick loses nothing, and an answer that arrives
twice finds the task moved on and changes nothing.

decide(task, event) is pure: it returns the effects (label, record, start, release, merge, page, item). run_effects carries them out
with gh and orca, from Factory's one coordinating chat (it never calls run-use). The old tick leaves repos listed under `core:` alone.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import time
from dataclasses import dataclass, replace
from typing import Callable, Optional

STATES = ('design', 'waiting-spec', 'build', 'checks', 'waiting-merge', 'done', 'stopped')
WORKING = ('design', 'build')
MARK = '<!-- factory '
RECORD = re.compile(r'<!-- factory (\{.*?\}) -->', re.S)
NUDGE_AFTER = int(os.environ.get('FACTORY_NUDGE_AFTER') or 3600)          # a worker with no progress for an hour gets one nudge (sf#901)
EXPIRE_AFTER = int(os.environ.get('FACTORY_EXPIRE_AFTER') or 3 * 3600)     # and after three hours its lease expires: a new worker on the same branch
CI_STUCK_AFTER = int(os.environ.get('FACTORY_CI_STUCK_AFTER') or 1800)       # CI that has not finished in half an hour is run on our own machine (owner, 9 Dec 2026: CI is not a blocker)
MAX_REWORK = 3


@dataclass(frozen=True)
class Lease:
    dispatch: str
    role: str
    branch: str
    machine: str = 'local'
    at: float = 0


@dataclass(frozen=True)
class Task:
    repo: str
    number: int
    title: str = ''
    body: str = ''
    state: str = 'design'
    labels: tuple = ()
    open: bool = True
    lease: Optional[Lease] = None
    branch: str = ''            # the task's one build branch, kept across restarts
    pr: Optional[int] = None
    head: str = ''              # the PR head the task last saw
    approved: str = ''          # the head the owner's Merge names
    reworks: int = 0
    item: Optional[int] = None
    nudged: str = ''            # the dispatch nudged under the current lease
    carry: str = ''             # an approved head whose conflict fix keeps the owner's Merge (fixing conflicts never needs him)
    page: str = ''              # the page the last worker named (the spec page)
    events: tuple = ()          # records after the last move, oldest first

    @property
    def id(self) -> str:
        return f'{self.repo}#{self.number}'


def record(kind: str, **data) -> str:
    return f'{MARK}{json.dumps({"kind": kind, **data}, sort_keys=True)} -->'


def records(comments) -> list:
    out = []
    for c in comments:
        for m in RECORD.finditer(c.get('body') or ''):
            try:
                out.append(json.loads(m.group(1)))
            except ValueError:
                continue
    return out


def parse(repo: str, issue: dict) -> Optional[Task]:
    """The task an issue is: its state: label and its records. An issue with no state: label is not a core task."""
    labels = tuple(l['name'] if isinstance(l, dict) else l for l in issue.get('labels') or ())
    states = [l[len('state:'):] for l in labels if l.startswith('state:') and l[len('state:'):] in STATES]
    if not states:
        return None
    t = Task(repo=repo, number=int(issue['number']), title=issue.get('title') or '', body=issue.get('body') or '', state=states[-1],
             labels=labels, open=(issue.get('state') or 'OPEN').upper() == 'OPEN')
    since = []
    for r in records(issue.get('comments') or ()):
        kind = r.get('kind')
        if kind == 'move':
            # the last move record is the state; the label mirrors it for people and search, and GitHub can serve a stale label
            # right after an edit (proof run: a conflict fix's done was read in waiting-merge, so its Merge did not carry)
            t, since = replace(t, state=r.get('to') if r.get('to') in STATES else t.state,
                               reworks=t.reworks + (r.get('to') == 'build' and r.get('rework', False))), []
            continue
        if kind == 'lease':
            t = replace(t, lease=Lease(r['dispatch'], r.get('role', ''), r.get('branch', ''), r.get('machine', 'local'), r.get('at', 0)),
                        branch=t.branch or r.get('branch', ''), nudged='')
        elif kind == 'release':
            t = replace(t, lease=None)
        elif kind == 'pr':
            t = replace(t, pr=int(r['pr']), head=r.get('head') or t.head)
        elif kind == 'approved':
            t = replace(t, approved=r.get('head') or '')
        elif kind == 'item':
            t = replace(t, item=int(r['item']))
        elif kind == 'nudge':
            t = replace(t, nudged=r.get('dispatch', ''))
        elif kind == 'page':
            t = replace(t, page=r.get('path', ''))
        elif kind == 'carry':
            t = replace(t, carry=r.get('head', ''))
        elif kind in ('done', 'answer'):
            since.append(r)
    return replace(t, events=tuple(since))


# ---- decide: pure ----------------------------------------------------------------------------------------------------------------

def move(task: Task, to: str, because: str, rework: bool = False) -> list:
    return [('label', to), ('record', record('move', to=to, because=because, **({'rework': True} if rework else {})))]


def start_worker(task: Task, role: str, why: str) -> list:
    """One worker for the task's role, on its one branch; never a second while a lease is held and its worker runs."""
    return [('start', role, task.branch, why)]


def release(task: Task) -> list:
    """Everything the task's lease owns ends here: its worker, its worktree (on any machine) and its pages."""
    return [('release',)] if task.lease is not None else []


def rework_or_stop(task: Task, because: str, note: str = '') -> list:
    if task.reworks >= MAX_REWORK:
        return move(task, 'stopped', because) + release(task) + [('item', 'needs-you', f'Stopped after {task.reworks} returns: {because}')]
    return move(task, 'build', because, rework=True) + [('record', record('approved', head=''))] + start_worker(task, 'build', note or because)


def on_worker_done(task: Task, event: dict) -> list:
    role = event.get('role')
    if task.state == 'design' and role == 'design':
        out = move(task, 'waiting-spec', 'design done')
        if event.get('page'):
            out.append(('record', record('page', path=event['page'])))
        return out + [('item', 'needs-you', 'The spec is ready: Approve spec or Change on its page')]
    if task.state == 'build' and role == 'build' and event.get('pr'):
        out = move(task, 'checks', 'build done') + [('record', record('pr', pr=int(event['pr']), head=event.get('head') or ''))]
        if task.carry and task.carry == task.approved and event.get('head'):
            out.append(('record', record('approved', head=event['head'], by='conflict fix of ' + task.carry)))
        return out
    return []


def fits(task: Task, gate: str) -> bool:
    return (gate in ('spec', 'change') and task.state == 'waiting-spec') or (gate in ('merge', 'back') and task.state == 'waiting-merge')


def on_answer(task: Task, event: dict) -> list:
    """An answer acts only in the state its page asked in; in any other state it changes nothing (the model's Ignore)."""
    gate = event.get('gate')
    if gate == 'hold':
        return [('item', 'waiting', f'On hold: {event.get("note") or "the owner held it"}')] if task.state != 'done' else []
    if not fits(task, gate):
        return []
    if gate == 'spec':
        return move(task, 'build', 'answer:spec') + start_worker(task, 'build', 'the owner approved the spec')
    if gate == 'change':
        return move(task, 'design', 'answer:change') + start_worker(task, 'design', event.get('note') or 'the owner asked for a change')
    if gate == 'back':
        return rework_or_stop(task, 'answer:back', event.get('note') or 'the owner sent it back')
    head = event.get('head') or task.head
    if head == task.approved:
        return []
    return [('record', record('approved', head=head))]


def on_ci(task: Task, event: dict) -> list:
    if task.state != 'checks' or event.get('head') != task.head:
        return []
    if event.get('result') == 'green':
        return move(task, 'waiting-merge', 'checks green') + [('page', 'review'),
                                                              ('item', 'needs-you', 'The PR is ready: Merge, Send back or Hold on its page')]
    if event.get('result') == 'red':
        return rework_or_stop(task, 'checks red', event.get('why') or 'the checks failed')
    if event.get('result') == 'stuck':
        return [('checks', task.head)]
    return []


def on_push(task: Task, event: dict) -> list:
    """The PR head moved: CI runs again on the new head, and the owner's Merge for the old head no longer counts."""
    if task.state not in ('checks', 'waiting-merge') or not event.get('head') or event['head'] == task.head:
        return []
    return move(task, 'checks', 'new head') + [('record', record('pr', pr=task.pr, head=event['head']))]


def on_merged(task: Task, event: dict) -> list:
    if task.state in ('done',):
        return []
    return move(task, 'done', 'merged' + (' by hand' if event.get('hand') else '')) + release(task) + [('item', 'done', 'Merged')]


def on_closed(task: Task, event: dict) -> list:
    return move(task, 'stopped', 'issue closed') + release(task) + [('item', 'canceled', 'The issue was closed')] \
        if task.state not in ('done', 'stopped') or task.lease else []


def on_lease_expired(task: Task, event: dict) -> list:
    """A worker lost or idle past the lease: one nudge first, then a new worker of the same role on the same branch."""
    if task.state not in WORKING or task.lease is None:
        return []
    if event.get('nudge'):
        return [('nudge', task.lease.dispatch), ('record', record('nudge', dispatch=task.lease.dispatch))] if task.nudged != task.lease.dispatch else []
    return [('stop', task.lease.dispatch)] + start_worker(task, task.state if task.state == 'build' else 'design',
                                                         f'restart: the {task.lease.role} worker {task.lease.dispatch} was lost')


def on_merge_ready(task: Task, event: dict) -> list:
    """The merge step may run: the owner's Merge names the current head and the checks passed on it."""
    if task.state == 'waiting-merge' and task.approved and task.approved == task.head:
        return [('merge', task.pr, task.head)]
    return []


def on_conflict(task: Task, event: dict) -> list:
    """The merge found the PR in conflict with main: the build worker merges main in and fixes it. It is no rework (no cap), and the
    owner's Merge carries to the fixed head, whose checks still run (owner: fixing conflicts and rebasing never need him)."""
    if task.state != 'waiting-merge':
        return []
    return move(task, 'build', 'conflict') + [('record', record('carry', head=task.approved))] + start_worker(
        task, 'build', 'Main moved and the PR conflicts with it: merge origin/main into your branch, fix the conflicts, run the checks, '
                       'push, and record done again with the same PR. Change nothing else.')


HANDLERS = {'worker-done': on_worker_done, 'answer': on_answer, 'ci': on_ci, 'push': on_push, 'merged': on_merged,
            'closed': on_closed, 'conflict': on_conflict, 'lease-expired': on_lease_expired, 'merge-ready': on_merge_ready}


def decide(task: Task, event: dict) -> list:
    handler = HANDLERS.get(event.get('kind'))
    return handler(task, event) if handler else []


def after(task: Task, effects: list) -> Task:
    """The task as the issue reads once the effects are written (so several events in one tick see each other's moves)."""
    for e in effects:
        if e[0] == 'label':
            task = replace(task, state=e[1], events=())
        elif e[0] == 'record':
            r = json.loads(RECORD.search(e[1]).group(1))
            if r['kind'] == 'move' and r.get('rework'):
                task = replace(task, reworks=task.reworks + 1)
            elif r['kind'] == 'pr':
                task = replace(task, pr=r['pr'], head=r.get('head') or task.head)
            elif r['kind'] == 'approved':
                task = replace(task, approved=r['head'])
            elif r['kind'] == 'nudge':
                task = replace(task, nudged=r['dispatch'])
        elif e[0] == 'release':
            task = replace(task, lease=None)
        elif e[0] == 'start':
            task = replace(task, branch=task.branch or e[2])
    return task


# ---- facts: what GitHub and Orca say ----------------------------------------------------------------------------------------------

def gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f'gh {" ".join(args[:4])}: {done.stderr.strip()[:300]}')
    return done.stdout


def orca(*args) -> str:
    done = subprocess.run(['orca', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f'orca {" ".join(args[:3])}: {(done.stderr or done.stdout).strip()[:300]}')
    return done.stdout


def load(repo: str) -> list:
    """Every open or recently closed issue of `repo` with a state: label."""
    got = json.loads(gh('issue', 'list', '-R', repo, '--state', 'all', '--limit', '200', '--search', 'label:"state:design","state:waiting-spec",'
                        '"state:build","state:checks","state:waiting-merge"', '--json', 'number,title,body,labels,comments,state') or '[]')
    return [t for t in (parse(repo, i) for i in got) if t is not None]


def pr_facts(repo: str, pr: int) -> dict:
    return json.loads(gh('pr', 'view', str(pr), '-R', repo, '--json', 'state,headRefOid,mergedAt,statusCheckRollup,comments') or '{}')


def ci_result(facts: dict, head: str, now: float) -> Optional[str]:
    """green / red / stuck / None (still running) for `head`. CI that finished counts; else a check our own machine ran at that head
    (owner, 9 Dec 2026: CI is not a blocker); CI missing, cancelled or running past CI_STUCK_AFTER is stuck."""
    runs = facts.get('statusCheckRollup') or []
    states = [(c.get('conclusion') or c.get('state') or c.get('status') or '').upper() for c in runs]
    if runs and any(s in ('FAILURE', 'ERROR', 'TIMED_OUT', 'ACTION_REQUIRED') for s in states):
        return 'red'
    if runs and all(s in ('SUCCESS', 'NEUTRAL', 'SKIPPED') for s in states):
        return 'green'
    ours = None
    for c in facts.get('comments') or []:
        m = re.search(r'<!-- factory-checks(-started)? (\{.*?\}) -->', c.get('body') or '')
        if m and json.loads(m.group(2)).get('head') == head:
            ours = 'running' if m.group(1) else ('green' if json.loads(m.group(2)).get('ok') else 'red')
    if ours in ('green', 'red'):
        return ours
    if ours == 'running':
        return None
    if not runs or any(s in ('CANCELLED', 'STALE', 'STARTUP_FAILURE') for s in states):
        return 'stuck'
    started = [_epoch(c['startedAt']) for c in runs if c.get('startedAt')]
    return 'stuck' if now - min(started, default=now) > CI_STUCK_AFTER else None


def _epoch(stamp: str) -> float:
    import calendar
    return calendar.timegm(time.strptime(stamp[:19].replace(' ', 'T'), '%Y-%m-%dT%H:%M:%S'))


def worker_facts(lease: Lease) -> dict:
    """Orca's view of the lease's worker: {'gone': bool, 'idle': seconds since it last moved}."""
    try:
        d = json.loads(orca('orchestration', 'worker-show', '--dispatch', lease.dispatch, '--json', '--full',
                            *([] if lease.machine == 'local' else ['--environment', lease.machine])))['result']
    except (RuntimeError, ValueError, KeyError):
        return {'gone': True, 'idle': 0}
    w, dsp = d.get('worker') or {}, d.get('dispatch') or {}
    gone = w.get('state') in ('failed', 'stopped', 'canceled', 'cancelled') or w.get('stage') == 'released'
    stamps = [s for s in (w.get('updatedAt'), dsp.get('lastHeartbeatAt'), dsp.get('progressUpdatedAt')) if s]
    last = max((_epoch(s) for s in stamps), default=time.time())
    return {'gone': gone, 'settled': w.get('state') == 'succeeded', 'idle': time.time() - last}


def events_of(task: Task, now: float, pr: Callable = pr_facts, worker: Callable = worker_facts) -> list:
    """The events a tick sees for a task, in order: the issue closed or the PR merged, the records after the last move, the PR's head
    and checks, the merge step's turn, and the lease's worker."""
    facts = pr(task.repo, task.pr) if task.pr else {}
    if facts.get('mergedAt'):       # before the closed issue: the merge's "Closes #n" closes it too
        return [{'kind': 'merged', 'hand': True}]
    if not task.open and task.state not in ('done', 'stopped'):
        return [{'kind': 'closed'}]
    out = []
    for r in task.events:
        out.append({**r, 'kind': 'worker-done'} if r['kind'] == 'done' else r)
    head = facts.get('headRefOid') or ''
    if head and head != task.head:
        out.append({'kind': 'push', 'head': head})
    if task.state == 'checks' and head:
        result = ci_result(facts, head, now)
        if result:
            out.append({'kind': 'ci', 'head': head, 'result': result})
    out.append({'kind': 'merge-ready'})
    if task.lease and task.state in WORKING and not any(e['kind'] == 'worker-done' for e in out):
        w = worker(task.lease)
        if w['gone'] or w.get('settled') or w['idle'] >= EXPIRE_AFTER:
            out.append({'kind': 'lease-expired'})
        elif w['idle'] >= NUDGE_AFTER:
            out.append({'kind': 'lease-expired', 'nudge': True})
    return out


def advance(task: Task, event: dict, run: Callable = None) -> Task:
    """The one function that moves a task: decide, then carry out on GitHub and Orca. Returns the task as the issue now reads."""
    effects = decide(task, event)
    if effects:
        (run or run_effects)(task, effects)
    return after(task, effects)


def fetch(repo: str, number: int) -> Optional[Task]:
    got = json.loads(gh('issue', 'view', str(number), '-R', repo, '--json', 'number,title,body,labels,comments,state') or '{}')
    return parse(repo, got)


def step(repo: str, number: int, run: Callable = None, now: Optional[float] = None, log: Callable = print) -> Optional[Task]:
    """Advance one task from fresh facts, one caller at a time: the tick, a worker's done and the owner's click can arrive together,
    and each reads the issue only after the one before it has written (an flock on the Mac; it holds nothing once released)."""
    import fcntl
    from pathlib import Path
    locks = Path.home() / '.cache' / 'factory' / 'locks'
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / f'{repo.replace("/", "__")}-{number}', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        task = fetch(repo, number)
        for event in events_of(task, now or time.time()) if task else ():
            before = task.state
            task = advance(task, event, run)
            if task.state != before:
                log(json.dumps({'task': task.id, 'action': 'move', 'from': before, 'to': task.state, 'event': event['kind']}))
        return task


def tick(repos, run: Callable = None, now: Optional[float] = None, log: Callable = print) -> int:
    """The slow safety net: every core task gets step() from its facts. Nothing is kept between ticks."""
    code = 0
    for repo in repos:
        try:
            tasks = load(repo)
        except RuntimeError as err:
            log(json.dumps({'action': 'skip', 'repo': repo, 'why': str(err)}))
            continue
        for task in tasks:
            try:
                step(repo, task.number, run, now, log)
            except Exception as err:    # noqa: BLE001 -- one task never stops the tick; its error is one line, never a filed issue
                log(json.dumps({'task': task.id, 'action': 'error', 'why': f'{type(err).__name__}: {err}'[:300]}))
                code = 1
    return code


# ---- effects: carried out on GitHub and Orca ---------------------------------------------------------------------------------------

BRIEF = """You are the {role} worker of {repo}#{number}: {title}

{body}

Read the issue, its comments and the branch before anything else: they are the whole state of the task (ADR 0046).
Commit and push to your worktree's branch{branch_note}. {why}
{role_brief}
When you are done, record it with
  {factory} done {repo}#{number} --role {role}{done_args}
and send worker_done. Never end your turn idle without one of those: a question for the owner goes through `bin/dispatch ask`.
"""
ROLE_BRIEF = {
    'design': 'Run the design session (/batch-grill-me on a grill-with-ui page; a task that says the design is small writes the spec '
              'itself), and end with the spec as one HTML page committed on the branch, named with --page <its absolute path>.',
    'build': 'Build the spec in the issue with /implement (/tdd where it fits), open a PR (ready, never a draft) with "Closes #<n>", and put '
             'the review notes in its description as a ```system.md fenced block (a heading, a sentence, a small mermaid flowchart of '
             'what changed); UI work also commits review/screens.json. The Mac builds the review page from them.',
}


def brief(task: Task, role: str, branch: str, why: str) -> str:
    from pathlib import Path
    return BRIEF.format(factory=Path(__file__).resolve().parent.parent / 'bin' / 'factory', role=role, repo=task.repo, number=task.number, title=task.title, body=task.body[:4000], branch_note=f' ({branch}, where the last worker left off)' if branch else '',
                        why=why, role_brief=ROLE_BRIEF.get(role, ''),
                        done_args=' --page <spec page path>' if role == 'design' else ' --pr <n>')


def run_effects(task: Task, effects: list, model: str = os.environ.get('FACTORY_MODEL') or 'anthropic/claude-opus-5-5') -> None:
    """Carry out decide's effects. Labels and records go to the issue first, so a crash after them repeats nothing on the next tick."""
    n, repo = str(task.number), task.repo
    for e in effects:
        kind = e[0]
        if kind == 'label':
            old = [l for l in task.labels if l.startswith('state:')]
            gh('label', 'create', f'state:{e[1]}', '-R', repo, '--force', '--color', 'ededed')
            gh('issue', 'edit', n, '-R', repo, '--add-label', f'state:{e[1]}', *sum((['--remove-label', l] for l in old if l != f'state:{e[1]}'), []))
            task = replace(task, labels=tuple(l for l in task.labels if not l.startswith('state:')) + (f'state:{e[1]}',))
        elif kind == 'record':
            gh('issue', 'comment', n, '-R', repo, '--body', e[1])
        elif kind == 'start':
            _, role, branch, why = e
            branch = branch or task.branch
            cmd = ['orchestration', 'worker-start', '--spec', brief(task, role, branch, why), '--agent', 'pi', '--model', model,
                   '--effort', 'medium', '--json']
            cmd += ['--worktree', f'branch:{branch}'] if branch else ['--worktree', 'new-top-level', '--name', f'{repo.split("/")[1]}-{n}',
                                                                       '--repo', f'name:{repo.split("/")[1]}']
            if task.item:
                cmd += ['--item', str(task.item)]
            got = json.loads(orca(*cmd))
            text = json.dumps(got)
            ctx = re.search(r'ctx_[0-9a-f]+', text).group(0)
            if not branch:      # the branch Orca gave the new worktree is the task's one branch from now on
                path = re.search(r'::(/[^"]+)', text)
                branch = subprocess.run(['git', '-C', path.group(1), 'branch', '--show-current'], capture_output=True,
                                        text=True).stdout.strip() if path else ''
            gh('issue', 'comment', n, '-R', repo, '--body', record('lease', dispatch=ctx, role=role, branch=branch, machine='local', at=time.time()))
            task = replace(task, lease=Lease(ctx, role, branch), branch=branch)
        elif kind == 'stop' or kind == 'release':
            lease = task.lease
            if lease:
                env = [] if lease.machine == 'local' else ['--environment', lease.machine]
                subprocess.run(['orca', 'orchestration', 'worker-stop', '--dispatch', lease.dispatch, *env], capture_output=True)
                if kind == 'release' and _pushed(lease.branch, repo):
                    subprocess.run(['orca', 'worktree', 'rm', '--worktree', f'branch:{lease.branch}', *env], capture_output=True)
            if kind == 'release':
                gh('issue', 'comment', n, '-R', repo, '--body', record('release'))
                task = replace(task, lease=None)
        elif kind == 'nudge':
            orca('orchestration', 'send', '--to', f'dispatch:{e[1]}', '--subject', f'{task.id}: no progress for an hour',
                 '--body', 'Your lease shows no progress for an hour. Carry on, or record where you are with `bin/dispatch core done` '
                           'or a question; after three hours a new worker takes the branch.', '--type', 'handoff')
        elif kind == 'merge':
            from dispatcher import mergestep
            if mergestep.merge(repo, e[1], e[2]) == 'conflict':
                run_effects(task, decide(task, {'kind': 'conflict'}), model)
        elif kind == 'checks':
            from dispatcher import mergestep
            mergestep.start_checks(repo, task.pr, e[1])
        elif kind == 'page':
            from dispatcher import pageserver
            pageserver.build_review(task)
        elif kind == 'item':
            _item(task, e[1], e[2])


def _pushed(branch: str, repo: str) -> bool:
    """The branch's work is on GitHub, so its worktree may go (never while work is unpushed)."""
    if not branch:
        return False
    try:
        gh('api', f'repos/{repo}/branches/{branch}', '--silent')
        return True
    except RuntimeError:
        return False


def _item(task: Task, status: str, note: str) -> None:
    if task.item is None:
        return
    args = ['bot', 'item', 'set', str(task.item), '--status', status]
    if status == 'needs-you':
        args += ['--comment', f'{note}. Page: {_page_url(task)}']
    elif status == 'waiting':
        args += ['--note', note[:200]]
    elif status == 'canceled':
        args += ['--reason', note]
    elif note:
        args += ['--comment', note]
    subprocess.run(['orca', *args], capture_output=True)


def _page_url(task: Task) -> str:
    from dispatcher import pageserver
    return pageserver.url(task)
