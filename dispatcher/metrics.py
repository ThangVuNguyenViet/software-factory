"""The factory's metrics (#652; owner, 6 Dec 2026, round 2: "per-step facts in the ledger, metrics per repo, a weekly page"). Facts only,
read from the issue (GitHub), the dispatcher's wake-up log and the sessions' own logs; plain code, no model call.

Per task (`task_facts`), each visit to a step: its start and end (the dispatcher's "dispatch: a -> b:" comments; the first step starts when
the issue was opened), split three ways:
  waiting on the owner  an owner gate from the moment its page is up (the grill: the design session's first state comment at that visit;
                        prototype-gate and merge-gate: arrival) to the owner's answer ("Approved <gate> by", "Owner answered ..."), and
                        every `dispatch ask` from the question to its answer comment;
  waiting on a machine  a worker step from arrival to the worker's start or resume (the wake-up log, on the machine that runs the
                        dispatcher; without it the wait is counted as work), the grill until its design session starts (that log, or
                        the workers block the start writes), and a gate from the owner's answer to the dispatcher's move;
  agent working         the rest.
Tokens and money come from the Spend line each session adds to its state comments (`spend_line`, Pi's own USD figure from its session
log): the figure is the session's running total, so each step gets the difference since that session's previous line.

Per repo (`repo_table`), over the tasks merged in a window: Warp Factories' four numbers (autonomy = merged with no Send back and no
Change; each step's median and p90; cost per merged PR, by size; PRs merged), flow efficiency with and without the owner's wait, and
first-time-right. `biggest` names the largest shares of the week's time or money, by repo, step and part.
Not counted (no facts yet): Antigravity sessions (no token counters) and commits the owner pushed himself (no author split)."""
from __future__ import annotations

import calendar
import importlib.machinery
import importlib.util
import math
import re
import statistics
import time
from pathlib import Path
from typing import Iterable, List

SPEND = re.compile(r'^Spend: session (\S+) on (\S+) \(([^)]*)\): ([\d,]+) tokens, \$([\d.]+)', re.M)
MOVE = re.compile(r'^dispatch: (\S+) -> (\S+):')
APPROVED = re.compile(r'^Approved (\w+) by ')
OWNER_ANSWER = re.compile(r'^Owner answered "([^"]+)"')
ASK = re.compile(r'^<!-- dispatch:ask id=(\w+) -->')
ASK_ANSWER = re.compile(r'^<!-- dispatch:ask-answer id=(\w+) -->')
STATE_MARK = '<!-- dispatch:state -->'
WORKERS_MARK = '<!-- dispatch:workers -->'
RESET = 'Rework count reset by owner.'
PARTS = ('agent', 'owner', 'machine')
ROOT = Path(__file__).resolve().parent.parent


def when(iso: str) -> float:
    return float(calendar.timegm(time.strptime(iso[:19], '%Y-%m-%dT%H:%M:%S')))


def parse_spend(text: str) -> list:
    """(session, machine, harness, tokens, usd) for each Spend line in a comment."""
    return [(m.group(1), m.group(2), m.group(3), int(m.group(4).replace(',', '')), float(m.group(5))) for m in SPEND.finditer(text or '')]


def spend_since_reset(comments) -> float:
    """USD the task's sessions spent since the owner's last reset of the rework count: each session's latest running total, less its
    total at the reset. The spend cap reads this."""
    latest, base = {}, {}
    for c in comments:
        body = c.get('body', '')
        if body.strip() == RESET:
            base = dict(latest)
        if body.startswith(STATE_MARK):
            for session, _m, _h, _t, usd in parse_spend(body):
                latest[session] = usd
    return round(sum(usd - base.get(s, 0.0) for s, usd in latest.items()), 2)


def _pi_cost():
    path = ROOT / 'libexec' / 'pi-cost'
    loader = importlib.machinery.SourceFileLoader('pi_cost', str(path))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('pi_cost', loader))
    loader.exec_module(module)
    return module


def spend_line(session_file, machine: str) -> str:
    """The Spend line for a state comment: this Pi session's tokens and USD so far, from its own log. '' with no readable log."""
    if not session_file or not Path(session_file).is_file():
        return ''
    pi = _pi_cost()
    try:
        got = pi.report(Path(session_file))
    except (pi.Unreadable, OSError):
        return ''
    models = sorted(got.get('byModel') or [], key=lambda m: -m.get('messageCount', 0))
    model = models[0]['model'] if models else 'unknown'
    return (f'Spend: session {got.get("resumeId") or Path(session_file).stem} on {machine} (pi {model}): '
            f'{got.get("totalTokens", 0):,} tokens, ${got.get("cost", 0.0):.2f} in this session so far.')


def session_spend(env, machine: str) -> str:
    """Red: not built yet (#662)."""
    return ''


def owner_commits(commits):
    """Red: not built yet (#662)."""
    return None


def _union(intervals: Iterable[tuple]) -> List[tuple]:
    out = []
    for a, b in sorted(i for i in intervals if i[1] > i[0]):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def _length(intervals) -> float:
    return sum(b - a for a, b in _union(intervals))


def _clip(a, b, start, end):
    return (max(a, start), min(b, end))


def task_facts(issue: dict, gates: dict, starts=(), now: float = 0.0) -> dict:
    """One task's facts from its issue (gh json: number, title, createdAt, closedAt, labels, comments with createdAt; `repo` added).
    gates: owner-gate step name -> gate name. starts: the dispatcher's wake-up rows (start, resume) for this task."""
    repo = issue.get('repo', '')
    task_id = f'{repo}#{issue["number"]}'
    created = when(issue['createdAt'])
    comments = sorted(({'at': when(c['createdAt']), 'body': c.get('body') or ''} for c in issue.get('comments') or [] if c.get('createdAt')),
                      key=lambda c: c['at'])
    labels = [l['name'] for l in issue.get('labels') or []]
    moves = [(c['at'], *MOVE.match(c['body']).groups()) for c in comments if MOVE.match(c['body'])]
    first = moves[0][1] if moves else next((l[5:] for l in labels if l.startswith('step:')), '')
    visits, step, start = [], first, created
    for t, _frm, to in moves:
        visits.append((step, start, t))
        step, start = to, t
    merged = next((t for t, frm, to in reversed(moves) if to == 'done'), None)
    if step != 'done' and step:
        end = when(issue['closedAt']) if issue.get('closedAt') else (now or time.time())
        visits.append((step, start, max(end, start)))
    rows = [r for r in starts if r.get('task') in (task_id, None) and r.get('kind') in ('start', 'resume')]
    asks = {}
    for c in comments:
        m = ASK.match(c['body'])
        if m:
            asks.setdefault(m.group(1), [c['at'], None])
        m = ASK_ANSWER.match(c['body'])
        if m and m.group(1) in asks and asks[m.group(1)][1] is None:
            asks[m.group(1)][1] = c['at']
    out_steps = []
    for name, s, e in visits:
        inside = [c for c in comments if s <= c['at'] < e]
        owner, machine = [], []
        gate = gates.get(name)
        if gate:
            if gate == 'grill':
                page = next((c['at'] for c in inside if c['body'].startswith(STATE_MARK)), None)
            else:
                page = s
            answer = next((c['at'] for c in inside if page is not None and c['at'] >= page and
                           ((APPROVED.match(c['body']) and APPROVED.match(c['body']).group(1) == gate) or OWNER_ANSWER.match(c['body']))), None)
            if page is not None:
                owner.append((page, answer if answer is not None else e))
            if answer is not None:
                machine.append((answer, e))
            if gate == 'grill':     # before its design session starts (a wake-up row, or the workers block the start writes) the task is queued
                begun = next((r['at'] for r in sorted(rows, key=lambda r: r['at']) if s <= r['at'] < e and r.get('step') in (None, name)), None) \
                    or next((c['at'] for c in inside if c['body'].startswith(WORKERS_MARK)), None)
                if begun is not None:
                    machine.append((s, begun))
        else:
            woke = next((r['at'] for r in sorted(rows, key=lambda r: r['at']) if s <= r['at'] < e and r.get('step') in (None, name)), None)
            if woke is not None:
                machine.append((s, woke))
        for asked, answered in asks.values():
            if asked < e and (answered or e) > s:
                owner.append(_clip(asked, answered or e, s, e))
        owner_s = _length(owner)
        machine_s = _length(owner + machine) - owner_s
        out_steps.append({'step': name, 'start': s, 'end': e, 'owner': owner_s, 'machine': machine_s,
                          'agent': (e - s) - owner_s - machine_s, 'usd': 0, 'tokens': 0})
    sessions, seen = {}, {}
    for c in comments:
        if not c['body'].startswith(STATE_MARK):
            continue
        for session, where, harness, tokens, usd in parse_spend(c['body']):
            was_usd, was_tokens = seen.get(session, (0.0, 0))
            seen[session] = (usd, tokens)
            sessions[session] = {'machine': where, 'harness': harness, 'usd': usd, 'tokens': tokens}
            span = next((x for x in out_steps if x['start'] <= c['at'] < x['end']), out_steps[-1] if out_steps else None)
            if span is not None:
                span['usd'] = round(span['usd'] + usd - was_usd, 6)
                span['tokens'] += tokens - was_tokens
    answers = [OWNER_ANSWER.match(c['body']).group(1) for c in comments if OWNER_ANSWER.match(c['body'])]
    artifacts = re.search(r'"pr": "?(\d+)', next((c['body'] for c in comments if c['body'].startswith(WORKERS_MARK)), ''))
    return {'id': task_id, 'repo': repo, 'number': issue['number'], 'title': issue.get('title', ''), 'created': created, 'merged': merged,
            'machine': next((l[3:] for l in labels if l.startswith('on:')), None), 'pr': artifacts.group(1) if artifacts else None,
            'steps': out_steps, 'sessions': sessions, 'usd': round(sum(v['usd'] for v in sessions.values()), 6),
            'tokens': sum(v['tokens'] for v in sessions.values()),
            'send_backs': answers.count('Send back'), 'changes': answers.count('Change'),
            # the spec went back: a return to the grill, or the prototype sent back from its gate
            'reworked_spec': any(to == 'grill' or (frm, to) == ('prototype-gate', 'prototype') for _t, frm, to in moves)}


def p90(values: list) -> float:
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _spread(values: list) -> dict:
    return {'median': statistics.median(values), 'p90': p90(values)}


def repo_table(facts: list, since: float, until: float) -> dict:
    """Per repo, over the tasks merged in [since, until): Warp's four numbers, flow efficiency, first-time-right. A repo with no merge
    in the window has no row."""
    out = {}
    for repo in sorted({f['repo'] for f in facts}):
        done = [f for f in facts if f['repo'] == repo and f.get('merged') is not None and since <= f['merged'] < until]
        if not done:
            continue
        per_step = {}
        for f in done:
            sums = {}
            for s in f['steps']:
                sums[s['step']] = sums.get(s['step'], 0) + (s['end'] - s['start'])
                per_step.setdefault(s['step'], {'values': [], 'visits': 0})['visits'] += 1
            for name, total in sums.items():
                per_step[name]['values'].append(total)
        length = sum(s['end'] - s['start'] for f in done for s in f['steps'])
        agent = sum(s['agent'] for f in done for s in f['steps'])
        owner = sum(s['owner'] for f in done for s in f['steps'])
        priced = [f for f in done if f['sessions']]        # a task with no Spend line has no known cost, never $0
        cost = {'median': statistics.median([f['usd'] for f in priced])} if priced else {}
        for size in ('small', 'big'):
            sized = [f['usd'] for f in priced if f.get('size') == size]
            if sized:
                cost[size] = statistics.median(sized)
        right = {'spec': sum(1 for f in done if not f['changes'] and not f.get('reworked_spec')) / len(done),
                 'merge': sum(1 for f in done if not f['send_backs']) / len(done)}
        ci = [f['ci_first'] for f in done if f.get('ci_first') is not None]
        if ci:
            right['ci'] = sum(1 for x in ci if x) / len(ci)
        out[repo] = {
            'merged': len(done),
            'autonomy': sum(1 for f in done if not f['send_backs'] and not f['changes']) / len(done),
            'steps': {name: {**_spread(v['values']), 'visits': v['visits']} for name, v in per_step.items()},
            'cycle': _spread([f['merged'] - f['created'] for f in done]),
            'cost': cost,
            'usd': round(sum(f['usd'] for f in priced), 2),
            'flow_efficiency': agent / length if length else 0.0,
            'flow_efficiency_no_owner': agent / (length - owner) if length - owner else 0.0,
            'first_time_right': right,
        }
    return out


def biggest(facts: list, n: int = 3) -> list:
    """The n largest shares of these tasks' time (by repo, step and part: agent, owner, machine) or money (by repo and step), largest
    first. Each names its numbers and the tasks behind them, for the issue that proposes a fix."""
    time_total = sum(s['end'] - s['start'] for f in facts for s in f['steps'])
    usd_total = sum(s['usd'] for f in facts for s in f['steps'])
    found = {}
    for f in facts:
        for s in f['steps']:
            for part in PARTS:
                row = found.setdefault((f['repo'], s['step'], part), {'value': 0.0, 'tasks': set()})
                row['value'] += s[part]
                if s[part] > 0:
                    row['tasks'].add(f['id'])
            row = found.setdefault((f['repo'], s['step'], 'spend'), {'value': 0.0, 'tasks': set()})
            row['value'] += s['usd']
            if s['usd'] > 0:
                row['tasks'].add(f['id'])
    ranked = []
    for (repo, step, part), row in found.items():
        total = usd_total if part == 'spend' else time_total
        if row['value'] > 0 and total:
            ranked.append({'repo': repo, 'step': step, 'part': part, 'value': row['value'], 'share': row['value'] / total,
                           'total': total, 'tasks': sorted(row['tasks'])})
    ranked.sort(key=lambda r: (-r['share'], r['repo'], r['step'], r['part']))
    return ranked[:n]
