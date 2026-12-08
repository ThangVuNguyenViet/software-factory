"""Where a new idea goes is GOD's judgement (owner, 6 Dec 2026; ADR 0026). Code only gives the facts and keeps the record:
`dispatch sessions --open` lists each open design session, `dispatch route` sends an idea to one as a new round (or records that a new
session starts), with GOD's one-line reason, and a redirect by the owner is recorded against the decision it corrects. No rule here
decides which session an idea belongs to."""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Callable, Optional

from . import ledger

DESIGN_STEPS = ('grill', 'prototype', 'prototype-gate')


def is_open(t, trackers) -> bool:
    """A design session still running: a tracker (its tickets filed, the idea still growing) or a task still being designed."""
    return bool(t.design) and not t.stopped and (t.id in trackers or t.step in DESIGN_STEPS)


def open_sessions(tasks, repo: Optional[str] = None, status: Callable = None, pr_files: Callable = None,
                  warm_minutes: int = 60, now: Optional[float] = None) -> list:
    """The facts GOD reads before it routes an idea: repo, issue, topic, intent, design doc, tickets and their files, last activity,
    warm or cold."""
    now = time.time() if now is None else now
    trackers = ledger.trackers(tasks)
    rows = []
    for t in tasks:
        if (repo and t.repo != repo) or not is_open(t, trackers):
            continue
        st, down = _look(status, t.design)
        last = getattr(st, 'finished_at', None)
        live = bool(getattr(st, 'live', False))
        kids = [c for c in tasks if c.repo == t.repo and ledger.parent_of(c) == t.number]
        rows.append({
            'repo': t.repo, 'issue': t.number, 'topic': t.title, 'intent': ' '.join((t.body or '').split())[:400],
            'step': 'tickets filed' if t.id in trackers else t.step,
            'design_doc': t.artifacts.get('design-doc') or t.artifacts.get('grill-session') or t.artifacts.get('grill-page'),
            'session': t.design.dispatch, 'machine': t.design.machine,
            'tickets': [{'issue': c.number, 'title': c.title, 'step': c.step,
                         'files': sorted(pr_files(c))[:20] if pr_files and c.artifacts.get('pr') else []} for c in kids],
            'last_activity': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(last)) if last else None,
            'warm': live and (last is None or now - last < warm_minutes * 60),
            'machine_down': down,
        })
    return rows


def _look(status: Optional[Callable], ref):
    """(status, machine_down): a session whose machine's Orca does not answer this tick (workers.MachineDown, sf#731) is a fact for the
    router, never an exception: the tick, `route` and `sessions` go on with the machines that answer (8 Dec 2026: every tick raised)."""
    from .workers import MachineDown
    if not status:
        return None, False
    try:
        return status(ref), False
    except MachineDown:
        return None, True


def log_path(state: Path) -> Path:
    return Path(state) / 'routes.jsonl'


def record(state: Path, idea: str, repo: str, to, why: str, origin: str, redirect_of: Optional[str] = None, now=None, facts=None,
           kind: Optional[str] = None) -> dict:
    row = {'id': 'route_' + hashlib.sha1(f'{idea}{repo}{to}{time.time()}'.encode()).hexdigest()[:10], 'idea': idea[:500], 'repo': repo,
           'to': to, 'why': why[:300], 'from': origin, 'at': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(now))}
    if redirect_of:
        row['redirect_of'] = redirect_of
    if kind:                    # 'fold': the fold guess (sf#686); a row without a kind is a route
        row['kind'] = kind
    if facts is not None:       # what the decision saw, so a replay asks the same question again
        row['facts'] = facts
    log_path(state).parent.mkdir(parents=True, exist_ok=True)
    with log_path(state).open('a') as f:
        f.write(json.dumps(row) + '\n')
    return row


def load(state: Path, folds: bool = False) -> list:
    """The routing decisions; with folds, the fold guesses and same-cause checks kept beside them too (sf#686, sf#920)."""
    try:
        rows = [json.loads(x) for x in log_path(state).read_text().splitlines() if x.strip()]
    except (OSError, ValueError):
        return []
    return rows if folds else [r for r in rows if r.get('kind') not in ('fold', 'same-cause')]


def stats(state: Path, since: float = 0) -> dict:
    rows = [r for r in load(state) if time.mktime(time.strptime(r['at'], '%Y-%m-%dT%H:%M:%S')) >= since]
    return {'routed_to_open_session': sum(1 for r in rows if r['to'] not in ('new', 'adhoc')),
            'new_session': sum(1 for r in rows if r['to'] == 'new'),
            'redirected_by_owner': sum(1 for r in rows if r.get('redirect_of')),
            'adhoc': sum(1 for r in rows if r['to'] == 'adhoc')}      # owner, 7 Dec 2026: work no ticket fits, done by GOD or one worker


def round_message(into, idea: str, why: str, origin: str) -> str:
    return (f'Task {into.id}: a new idea for this design, sent by GOD (ADR 0026; why here: {why}). From: {origin}.\n\n> '
            + idea.replace('\n', '\n> ') +
            f'\n\nAdd it to your grill page as a new round and grill it like the rest. When the owner approves it, file it with '
            f'`bin/dispatch file-change "<the ticket>" --repo {into.repo} --from <your dispatch id> --parent {into.number} --blocked-by <#N|none>`, with its '
            f'state comment and the design doc link. If it is not about this design, say so on the page; the owner decides.\n')


def issue_note(idea: str, why: str, origin: str) -> str:
    return f'New idea sent to this design session as a round by GOD ({why}). From: {origin}.\n\n> ' + idea.replace('\n', '\n> ')


# The routing guidance GOD reads in its SOUL and the intake check sends with the facts: one text, so both judge alike (owner, 6 Dec 2026).
GUIDANCE = ('Resume before new: when one open design session below is about the same thing as the idea (the same feature, flow or '
            'screen, or a follow-up to what it decided), the idea goes there as a new round. Start a new session only when none is. When '
            'two fit, pick the closer one; when unsure, pick and say why in one line, so the owner can redirect.')


def prompt(idea_title: str, idea_body: str, rows: list) -> str:
    listed = '\n'.join(
        f'- #{r["issue"]} {r["topic"]} ({r["step"]}; {"warm" if r["warm"] else "cold"}; last activity {r["last_activity"] or "unknown"})\n'
        f'  intent: {r["intent"][:300]}\n'
        + (f'  tickets: {"; ".join(t["title"] + (" [" + ", ".join(t["files"][:6]) + "]" if t["files"] else "") for t in r["tickets"])[:400]}\n'
           if r['tickets'] else '')
        for r in rows)
    return (f'{GUIDANCE}\nAnswer {{"to": <issue number or "new">, "why": "<one short sentence>"}}.\n\n'
            f'Idea: {idea_title}\n{idea_body[:3000]}\n\nOpen design sessions in this repo:\n{listed}')


ROUTE_MARK = 'Route: route_'


def needs_intake(task, tasks=()) -> bool:
    """A new step:grill issue nobody routed yet (audit A4, 6 Dec 2026): filed by code (a retro, a failure, an outcome) or by hand. GOD's own
    filings carry their route id, a design session's children name their parent, and a settled change is already approved."""
    from .ledger import parent_of, planned_child
    # a fix issue is never routed: its signature de-duplicates it, and closing it into a session made the next tick file it again
    # (sf#631, #632 on 6 Dec 2026)
    return (not task.workers and task.step == 'grill' and not task.stopped and not task.approvals and 'intake' not in task.artifacts
            and not getattr(task, 'fix', False)
            and not getattr(task, 'signal', False)      # a signal ticket is a settled bug of its own (sf#830, carehub ADR-0020)
            and ROUTE_MARK not in (task.body or '') and parent_of(task) is None
            # the owner's label and a design issue's planned children are never routed: they run as their own task (sf#686, ADR 0030)
            and not task.separate and not planned_child(task, tasks))


def record_redirect(state: Path, task) -> Optional[dict]:
    """The owner reopened an issue the dispatcher closed and labelled it separate (sf#686): his redirect is recorded once against the
    decision it corrects (the intake's route or the fold guess), so the replay bench counts it as the right answer."""
    if not getattr(task, 'separate', False):
        return None
    rows = load(state, folds=True)
    corrected = {r['redirect_of'] for r in rows if r.get('redirect_of')}
    origins = (f'intake of #{task.number}', f'fold guess of #{task.number}')
    last = next((r for r in reversed(rows) if r.get('repo') == task.repo and not r.get('redirect_of') and r.get('from') in origins), None)
    if last is None or str(last['to']) == 'new' or last['id'] in corrected or task.artifacts.get('redirect-recorded') == last['id']:
        return None     # never closed, or already recorded
    return record(state, last['idea'], task.repo, 'new', 'owner reopened with separate', 'owner', redirect_of=last['id'], kind=last.get('kind'))


def open_deep_dives(state: Path, repo: Optional[str] = None, status: Callable = None, warm_minutes: int = 60, now=None) -> list:
    """Audit A1: the deep-dive sessions GOD started (`dispatch session`) whose worker still lives, so GOD resumes a related one with
    `orca orchestration send` instead of starting another."""
    from . import sessions
    from .ledger import WorkerRef
    now = time.time() if now is None else now
    try:
        lines = sessions.log_path(state).read_text().splitlines()
    except OSError:
        return []
    started = {}
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('request') and row.get('dispatch'):
            started.setdefault(row['id'], row)
            started[row['id']].update({k: v for k, v in row.items() if v})
    out = []
    for row in started.values():
        if repo and row.get('repo') != repo:
            continue
        st, down = _look(status, WorkerRef(row['dispatch'], row.get('run'), row.get('machine', 'local'), 'session', 'session'))
        if st is not None and not st.live:
            continue
        last = getattr(st, 'finished_at', None)
        out.append({'kind': 'deep dive', 'session': row['dispatch'], 'id': row['id'], 'repo': row.get('repo'), 'topic': row['request'][:200],
                    'machine': row.get('machine', 'local'), 'page': row.get('page'), 'started': row.get('at'),
                    'last_activity': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(last)) if last else None,
                    'warm': not down and (last is None or now - last < warm_minutes * 60), 'machine_down': down,
                    'resume': f'orca orchestration send --to dispatch:{row["dispatch"]} --subject "<the request>" --body "<his words>"'})
    return out


def fold_facts(candidates) -> list:
    """The open tasks a fold guess saw, as a routes.jsonl row keeps them."""
    return [{'number': t.number, 'title': t.title, 'body': (t.body or '')[:300]} for t in candidates]


def fold_prompt_for(row: dict) -> str:
    """The fold question a recorded fold guess (origin 'fold guess of #n') is asked again with."""
    from types import SimpleNamespace
    from .classify import fold_prompt
    title, _, body = row['idea'].partition('\n')
    number = int(re.search(r'#(\d+)', row.get('from', '')).group(1))
    return fold_prompt(SimpleNamespace(number=number, title=title, body=body), [SimpleNamespace(**f) for f in row['facts']])


def same_cause_prompt_for(row: dict) -> str:
    """The same-cause question a recorded file-change check (sf#920; origin 'file-change from <where>') is asked again with."""
    from .classify import same_cause_prompt
    return same_cause_prompt(row['idea'], row.get('from', '')[len('file-change from '):], row['facts'])


def replay(state: Path, ask: Callable[[str], dict]) -> dict:
    """The replay judge for routing (owner, 6 Dec 2026): each recorded decision is asked again with the facts it saw and the current
    guidance. The right answer is the owner's redirect when he made one, else the recorded decision. Per decision type (to an open
    session, new, fold: the fold guess): how many, how many the model gets right, and the misses."""
    rows = load(state, folds=True)
    fixed = {r['redirect_of']: r['to'] for r in rows if r.get('redirect_of')}
    out = {}
    for r in rows:
        if r.get('redirect_of') or r.get('facts') is None:
            continue
        right = fixed.get(r['id'], r['to'])
        title, _, body = r['idea'].partition('\n')
        if r.get('kind') == 'fold':      # the fold guess (sf#686), asked again with the open tasks it saw
            kind = 'fold'
            got = str((ask(fold_prompt_for(r)) or {}).get('task') or 'new').lstrip('#')
        elif r.get('kind') == 'same-cause':     # file-change's check (sf#920), asked again with the open issues it saw
            kind = 'same-cause'
            got = str((ask(same_cause_prompt_for(r)) or {}).get('issue') or 'new').lstrip('#')
        else:
            kind = 'new' if right == 'new' else 'open session'
            got = str((ask(prompt(title, body, r['facts'])) or {}).get('to') or 'new').lstrip('#')
        row = out.setdefault(kind, {'cases': 0, 'right': 0, 'misses': []})
        row['cases'] += 1
        if got == str(right):
            row['right'] += 1
        else:
            row['misses'].append({'route': r['id'], 'idea': r['idea'][:120], 'expected': right, 'got': got})
    return out
