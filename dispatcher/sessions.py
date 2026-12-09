"""`dispatch session "<owner request>"`: GOD's walkthroughs, deep dives and research (owner, 5 Dec 2026: "one main workflow"; anything that
is not a product change is a free, steerable session). One worker in GOD's own chat Run (worker-start without --run: the caller's Run),
briefed in the owner's words, opened for him in Orca at once; its grill-with-ui page opens in his Chrome with `dispatch session-open`.
No issue, no steps, no gates. Every session is a line in <state>/sessions.jsonl. Plain code, no model call."""
from __future__ import annotations

import calendar
import hashlib
import json
import re
import socket
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Optional

from . import focus, workers
from .ledger import WorkerRef

BRIEF = '''The owner asked GOD for this, in his words:

> {request}

This is a live session with him, not a task: no issue, no steps, no gates, and nothing here merges on its own.
- Work with him while he watches. For a walkthrough, a deep dive or research, put a grill-with-ui page up (its topic is his request,
  round 1 as soon as you have something to show) and run `{sf}/bin/dispatch session-open {id} --url <page url>`: it opens in his
  Chrome. A plain question is answered in this chat.
- Show how it works today first, as a picture when one fits (an archify graph, the current screens).
- Explore, prototype and explain freely. Any change to a product goes through `{sf}/bin/dispatch file-change "<what to change, in his
  words>" --repo <owner/repo> --from {id} [--file <notes or screenshot>] [--blocked-by <#N>]`, never an edit you push: it files a step:grill issue and the
  dispatcher runs it through its own thread. The product repos' pre-push hook refuses a push from a branch that is not a task's.
  Before you file one, read `{sf}/bin/dispatch sessions --open --repo <owner/repo>`: when an open design session is about the same
  thing, add the idea there instead (`{sf}/bin/dispatch route "<the idea>" --repo <owner/repo> --to <its issue> --why "<one line>"
  --from {id}`); it becomes a new round on that session's page (ADR 0026). When you already settled the change with the owner here,
  file it with `--settled --decided "<his decisions, in his words>"`: it arrives grilled and goes to an implementor, and nobody asks him
  again; when it is not settled yet, grill it here first.
- Before you wait on a long run, send one status (`orca orchestration send --type status --subject "Waiting: <what>"`); when you are done,
  send worker_done with what came out and the issues you filed.
'''


def log_path(state: Path) -> Path:
    return Path(state) / 'sessions.jsonl'


def find(state: Path, session_id: str):
    try:
        lines = log_path(state).read_text().splitlines()
    except OSError:
        return None
    for line in reversed(lines):
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('id') == session_id and row.get('request'):
            return row
    return None


def start(config, state: Path, request: str, repo: str, machine: str = 'local', dry_run: bool = False) -> dict:
    request = request.strip()
    if not request:
        return {'ok': False, 'error': 'say what the owner asked for'}
    sid = 's' + hashlib.sha1(f'{request}{time.time()}'.encode()).hexdigest()[:8]
    folder = Path(state) / 'sessions'
    folder.mkdir(parents=True, exist_ok=True)
    brief = folder / f'{sid}.md'
    sf = str(Path(__file__).resolve().parent.parent) if machine == 'local' else '~/Workspace/software-factory'
    brief.write_text(BRIEF.format(request=request.replace('\n', '\n> '), id=sid, sf=sf))
    name = repo.split('/')[-1]
    title = re.sub(r'\s+', ' ', request)[:80]
    worker = config.worker_for('session')
    cmd = ['orchestration', 'worker-start', '--spec-file', str(brief), '--agent', worker.agent, '--worktree', 'new-top-level',
           '--name', f'session-{sid}', '--repo', f'name:{name}', '--task-title', title, '--json']
    if worker.model:
        cmd += ['--model', worker.model] + (['--effort', worker.effort] if worker.effort else [])
    if machine != 'local':
        cmd += ['--on', machine]
    row = {'id': sid, 'at': time.strftime('%Y-%m-%dT%H:%M:%S'), 'request': request, 'repo': repo, 'machine': machine}
    if dry_run:
        return {'ok': True, 'dry_run': True, 'cmd': ['orca', *cmd], **row}
    out = workers._orca(cmd)        # no --run: the worker joins the caller's Run, GOD's chat Run, never the dispatcher's
    ctx = re.search(r'ctx_[0-9a-f]+', out)
    run = re.search(r'run_[0-9a-f]+', out)
    row.update(dispatch=ctx.group(0) if ctx else None, run=run.group(0) if run else None)
    with log_path(state).open('a') as f:
        f.write(json.dumps(row) + '\n')
    opened = False
    if ctx:
        try:        # the owner sees the session at once (it takes his focus)
            workers.open_thread(WorkerRef(ctx.group(0), row['run'], machine, 'session', 'session'))
            opened = True
        except workers.OrcaError:
            pass
    return {'ok': bool(ctx), 'opened': opened, **row}


def open_page(state: Path, session_id: str, url: str) -> dict:
    """The session's page opens in the owner's Chrome (through a tunnel when the worker is on another machine)."""
    row = find(state, session_id)
    if row is None:
        return {'ok': False, 'error': f'no session {session_id} in {log_path(state)}'}
    who = SimpleNamespace(repo=f'session/{session_id}', number=0, machine=row.get('machine', 'local'))
    try:
        opened = focus.focus(state, who, 'session', url, row.get('machine'))
    except focus.FocusError as err:
        return {'ok': False, 'error': str(err)[:300]}
    with log_path(state).open('a') as f:
        f.write(json.dumps({**row, 'page': url, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}) + '\n')
    return {'ok': True, 'opened': bool(opened), 'url': url}


FOOTER = 'Filed with `dispatch file-change`'
RECENT = 24 * 3600      # "within a day" (sf#920): any open file-change issue this young is compared, whatever it came from
MAX_CANDIDATES = 15


def _created(issue: dict) -> Optional[float]:
    try:
        return calendar.timegm(time.strptime(issue['createdAt'], '%Y-%m-%dT%H:%M:%SZ'))
    except (KeyError, TypeError, ValueError):
        return None


def same_cause_candidates(repo: str, from_line: str, issues, now: float) -> list:
    """The open issues a new filing could repeat (sf#920), from code alone: issues of this repo filed by `file-change` that carry the same
    From line (any age while open), or any other such issue filed in the last 24 hours; newest first, at most 15. Whether one is the same
    cause is the cheap model's call."""
    out = []
    for i in issues:
        if i.get('closed') or str(i.get('state') or 'OPEN').upper() != 'OPEN':
            continue
        url = (i.get('url') or '').lower()
        if url and f'github.com/{repo.lower()}/issues/' not in url:
            continue
        body = i.get('body') or ''
        if FOOTER not in body:
            continue
        made = _created(i)
        if from_line in body.splitlines() or (made is not None and now - made <= RECENT):
            out.append(i)
    return sorted(out, key=lambda i: int(i['number']), reverse=True)[:MAX_CANDIDATES]


def _same_cause(state: Path, repo: str, change: str, where: str, gh, GhError):
    """The open issue this filing repeats, and why; (None, None) when none does or the model gives no answer (a new issue is filed)."""
    from . import classify, route as routemod
    try:
        listed = json.loads(gh('issue', 'list', '-R', repo, '--state', 'open', '--limit', '200', '--json', 'number,title,body,createdAt,url') or '[]')
    except (GhError, ValueError):
        return None, None
    found = same_cause_candidates(repo, f'From: {where}.', listed, time.time())
    if not found:
        return None, None
    got = classify.ask(state, f'{repo}#new', 'same-cause', classify.same_cause_prompt(change, where, found)) or {}
    pick = next((i for i in found if str(i['number']) == str(got.get('issue')).lstrip('#')), None)
    why = str(got.get('why') or 'no answer')[:300]
    routemod.record(state, change, repo, int(pick['number']) if pick else 'new', why, f'file-change from {where}',
                    facts=routemod.fold_facts([SimpleNamespace(number=i['number'], title=i.get('title', ''), body=i.get('body')) for i in found]),
                    kind='same-cause')
    return pick, (why if pick else None)


def _link(state: Path, repo: str, into: dict, change: str, where: str, why: str, attached, gh) -> None:
    """The report lands on the issue that owns its cause; its primary thread, when it has one, is told once (as fold tells it)."""
    from . import ledger
    n = into['number']
    note = (f'Also reported from {where} ({why}). Linked here as the same cause instead of a new issue (sf#920); refile it with '
            f'`dispatch file-change --separate` to run it as its own task.\n\n{change}'
            + (f'\n\nAttached on {socket.gethostname()}:\n' + ''.join(f'- `{f}`\n' for f in attached) if attached else ''))
    gh('issue', 'comment', str(n), '-R', repo, '--body', note)
    try:
        got = json.loads(gh('issue', 'view', str(n), '-R', repo, '--json', 'number,title,body,labels,comments') or '{}')
        task = ledger.parse_task(repo, {'number': n, **got})
    except (ledger.GhError, ValueError):
        task = None
    if task is None or task.primary is None:
        return
    msg = Path(state) / 'briefs' / f'{repo.replace("/", "__")}-{n}-same-cause-{int(time.time())}.md'
    msg.parent.mkdir(parents=True, exist_ok=True)
    msg.write_text(f'Task {task.id}: the same cause was reported again from {where} ({why}). Read it on #{n}. If it changes the design you '
                   f'agreed with the owner, add it as one round on your design session page; otherwise build it into the same PR.\n')
    workers.send(task.primary, f'{task.id}: the same cause reported again'[:140], msg, task_id=task.id)


def file_change(state: Path, repo: str, change: str, origin: str, files=(), parent=None, route=None, blocked_by=(), separate=False, settled=False) -> dict:
    """`dispatch file-change`: a change that came out of a session becomes a step:grill issue in the owner's words, linked to where it came
    from, with the notes or screenshots named. The dispatcher starts it on its own (owner, 5 Dec 2026: every product change goes through
    an issue, the dispatcher and the task's primary thread)."""
    from .ledger import ensure_label, gh, GhError
    change = change.strip()
    if not change:
        return {'ok': False, 'error': 'say what to change'}
    from . import stack
    none = [r for r in blocked_by or () if r.strip().lower() == 'none']
    if none and len(none) != len(blocked_by):
        return {'ok': False, 'error': '--blocked-by none means it waits for no ticket: drop it or the tickets'}
    blocked_by = [stack.full_ref(r, repo) for r in blocked_by or () if not none]
    if None in blocked_by:
        return {'ok': False, 'error': '--blocked-by takes #N, owner/repo#N or none'}
    if parent and not blocked_by and not none:      # sf#778: a series' order lived only in its design doc, so a later ticket built first
        return {'ok': False, 'error': f'a ticket filed under #{parent} states what it waits for: add --blocked-by #N for each ticket that must '
                                      'be ready first, or --blocked-by none when it can start now'}
    named = [r for r in stack.prose(change, repo, '') if r not in blocked_by]
    if named and not re.match(r'(retro|outcome|fix)\b', origin):     # ADR 0030: the filing door states its edges
        flags = ' '.join(f'--blocked-by {stack.short(r, repo)}' for r in named)
        return {'ok': False, 'error': f'names {", ".join(stack.short(r, repo) for r in named)} as a dependency: add {flags}'}
    title = re.sub(r'\s+', ' ', change.splitlines()[0])[:90]
    row = find(state, origin)
    where = f'GOD session {origin} ("{row["request"][:120]}")' if row else origin
    attached = [str(Path(f).expanduser().resolve()) for f in files or ()]
    missing = [f for f in attached if not Path(f).exists()]
    if missing:
        return {'ok': False, 'error': f'not found: {", ".join(missing)}'}
    body = (f'{change}\n\nFrom: {where}.' + (f'\n\nAttached on {socket.gethostname()}:\n' + ''.join(f'- `{f}`\n' for f in attached) if attached else '')
            + (f'\n\nParent #{parent}: approved in its design session (ADR 0026); the design doc and decisions are on #{parent}.' if parent else '')
            + (f'\n\nRoute: {route if route.startswith("route_") else "route_" + route}.' if route
               else '\n\nRoute: route_by_session.' if not re.match(r'(retro|outcome|fix|metrics)\b', origin) and origin != 'GOD chat' else '')
            + '\n\nFiled with `dispatch file-change`; the dispatcher starts it with a design session.')
    for ref in blocked_by:
        body = stack.section_body(body, ref, repo)
    if none:
        body = body.rstrip() + '\n\n## Blocked by\n\nNone (can start immediately)\n'
    if not (parent or settled or separate):     # a planned split, a settled change and a --separate filing are their own task (sf#920)
        into, why = _same_cause(state, repo, change, where, gh, GhError)
        if into is not None:
            url = into.get('url') or f'https://github.com/{repo}/issues/{into["number"]}'
            try:
                _link(state, repo, into, change, where, why, attached, gh)
            except (GhError, workers.OrcaError) as err:
                return {'ok': False, 'error': f'linking #{into["number"]}: {str(err)[:300]}'}
            log_path(state).parent.mkdir(parents=True, exist_ok=True)
            with log_path(state).open('a') as f:
                f.write(json.dumps({'id': origin, 'linked': url, 'repo': repo, 'why': why, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}) + '\n')
            return {'ok': True, 'url': url, 'linked': True, 'why': why}
    labels = ['step:grill'] + (['separate'] if separate else [])
    try:
        for label in labels:
            ensure_label(repo, label)
        url = gh('issue', 'create', '-R', repo, '--title', title, '--body', body, *[a for l in labels for a in ('--label', l)]).strip().splitlines()[-1]
    except GhError as err:
        return {'ok': False, 'error': str(err)[:300]}
    number = url.rstrip('/').rsplit('/', 1)[-1]
    for ref in blocked_by:      # the section is in the body; GitHub's own link too where the API allows it
        stack.link_native(SimpleNamespace(repo=repo, number=number), ref, gh)
    if parent:      # the tracker lists its tickets: ledger.trackers keeps it off the queue and fold reads its children
        try:
            got = json.loads(gh('issue', 'view', str(parent), '-R', repo, '--json', 'body') or '{}')
            number = url.rstrip('/').rsplit('/', 1)[-1]
            gh('issue', 'edit', str(parent), '-R', repo, '--body', (got.get('body') or '').rstrip() + f'\n- #{number} {title}')
        except (GhError, ValueError) as err:
            return {'ok': True, 'url': url, 'warning': f'not listed on #{parent}: {str(err)[:200]}'}
    log_path(state).parent.mkdir(parents=True, exist_ok=True)
    with log_path(state).open('a') as f:
        f.write(json.dumps({'id': origin, 'filed': url, 'repo': repo, 'parent': parent, 'at': time.strftime('%Y-%m-%dT%H:%M:%S')}) + '\n')
    return {'ok': True, 'url': url}
