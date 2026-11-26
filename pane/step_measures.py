"""Cost and time per step of a profile's workflow graph, and the alert when a step overspends (T-73, owner 2026-11-27). Pure data from
Pane's own records, no model call to measure, draw or alert.

    runs(profile, n=10, db=None)            the last n runs of the profile: [{id, name, started, steps: [instance, ...]}]
    measure(profile, n=10, ...)             {profile, runs, steps: {step: measures}, repeats: [edge], marks: {step: [mark]}, total_usd}
    mermaid(profile, report, plain=False)   the graph source: agent steps (plus the merge step) joined through the script steps between
                                            them; with measures each node carries its numbers, a budget class and its improvement marks
    alert(...) / check(...)                 one card per (run, step) over its budget, never twice

A run is one Pane whose worktree name starts with the profile name (sf-matt-ticket, sf-matt-pocock) in ~/.pane/sessions.db. Its steps
are its tool panels titled "<agent> · <step>"; a script step's panel ("Rebase #302") counts as a rebase. The same step twice in one
run is a rerun. A model call (Claude: `usage_events` of the run's folder; Pi: its session file, read with libexec/pi-cost's parser, only
for a call Claude's rows do not already hold) belongs to the newest step tab created at or before it. Dollars are list prices
(~/.pane/openrouter-prices.json), the way the 2026-11-26 retros priced them. Minutes are the working time of the step's own calls (each gap
between two calls counts up to 5 minutes), so a step waiting on the person is not billed as work.

Budgets sit in the profile next to the step (`budget: { usd: 3, minutes: 30 }`). A node is within its budget, over it, or far over
it (twice or more) by the mean of its per-run numbers over the window. The alert card goes through pane/next_work's ledger, keyed by
run and step, so a second check or a restart posts nothing, and through review_card.ask_choices (the orchestrator in a Session,
notify elsewhere).

Environment: SF_PANE_DB (sessions.db), SF_PRICES (price table), SF_PI_SESSIONS (Pi's sessions folder), SF_WORKER_MODELS_LEDGER (T-70's
launch record, read when present). The module parses on Python 3.9.
"""

import importlib.machinery
import importlib.util
import json
import os
import re
import sqlite3
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify_graph
import cards
import choices as pane_choices
import next_work
import review_card

ROOT = Path(__file__).resolve().parent.parent
PROFILES = ROOT / 'pane' / 'profiles'
TITLE = re.compile(r'^([\w-]+) · ([\w-]+)$')
REBASE = re.compile(r'^Rebase #\d+')
SEND_BACK_FROM = ('review', 'review-ui')
OPUS_SHARE = 0.2  # an Opus step holding this share of the window's spend is named for Sonnet
RERUN_RATE = 0.5  # reruns per run at or above this are marked
FAR = 2.0
IDLE_MS = 5 * 60 * 1000  # a gap between two calls of a step longer than this is the step waiting, not working


def now_ms():
    return int(datetime.now(timezone.utc).timestamp() * 1000)


def db_path():
    return Path(os.environ.get('SF_PANE_DB') or Path.home() / '.pane' / 'sessions.db')


def connect(db=None):
    return sqlite3.connect(f'file:{db or db_path()}?mode=ro', uri=True)


def ms(text):
    """Milliseconds of a sessions.db DATETIME (UTC, 'YYYY-MM-DD HH:MM:SS')."""
    return int(datetime.strptime(text[:19], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc).timestamp() * 1000)


# Prices ----------------------------------------------------------------------------------------------------------------------


def prices(path=None):
    path = Path(path or os.environ.get('SF_PRICES') or Path.home() / '.pane' / 'openrouter-prices.json')
    try:
        table = json.loads(path.read_text())['models']
    except (OSError, ValueError, KeyError):
        return {}
    return {row['model']: row for row in table}


def price_of(table, model):
    """The price row of a model id as Claude, Pi or the table spells it: claude-opus-5-5, claude-opus-5.5, claude-haiku-4-5-20251001."""
    name = re.sub(r'-\d{8}$', '', str(model or ''))
    for candidate in (name, re.sub(r'-(\d)$', r'.\1', name), re.sub(r'-(\d+)-(\d+)$', r'-\1.\2', name)):
        if candidate in table:
            return table[candidate]
    return None


def dollars(table, model, input_=0, output=0, cache_read=0, cache_write=0):
    row = price_of(table, model)
    if not row:
        return 0.0
    return (input_ * row['inputPerMTok'] + output * row['outputPerMTok'] + cache_read * row['cacheReadPerMTok']
            + cache_write * row['cacheWritePerMTok']) / 1e6  # fmt: skip


# Calls -----------------------------------------------------------------------------------------------------------------------


def pi_cost_module():
    path = ROOT / 'libexec' / 'pi-cost'
    loader = importlib.machinery.SourceFileLoader('pi_cost', str(path))
    spec = importlib.util.spec_from_loader('pi_cost', loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


def pi_calls(cwd):
    """[(timestamp_ms, model, provider, input, output, cacheRead, cacheWrite)] of the Pi sessions started in a folder."""
    base = os.environ.get('SF_PI_SESSIONS')
    root = Path(base) if base else Path.home() / '.pi' / 'agent' / 'sessions'
    folder = root / ('--' + str(cwd).strip('/').replace('/', '-') + '--')
    if not folder.is_dir():
        return []
    reader, rows = pi_cost_module(), []
    for path in sorted(folder.glob('*.jsonl')):
        try:
            parsed, _ = reader.entries(path)
        except reader.Unreadable:
            continue
        model = provider = None
        seen = set()
        for entry in parsed:
            if entry.get('type') == 'model_change':
                model, provider = entry.get('modelId'), entry.get('provider')
                continue
            message = entry.get('message') or {}
            if entry.get('type') != 'message' or message.get('role') != 'assistant' or not message.get('usage'):
                continue
            if entry.get('id') in seen:
                continue
            seen.add(entry.get('id'))
            usage = message['usage']
            try:
                at = int(datetime.fromisoformat(str(entry['timestamp']).replace('Z', '+00:00')).timestamp() * 1000)
            except (KeyError, ValueError):
                continue
            rows.append((at, message.get('model') or model, message.get('provider') or provider, int(usage.get('input') or 0),
                         int(usage.get('output') or 0), int(usage.get('cacheRead') or 0), int(usage.get('cacheWrite') or 0)))  # fmt: skip
    return rows


def calls_of(db, cwd, table):
    """[{at, model, tokens, usd}] of a run's folder, oldest first: Claude's usage rows, plus the Pi calls Claude's rows lack."""
    out = []
    for at, model, i, o, cr, cw in db.execute(
        'select timestamp_ms, model, input_tokens, output_tokens, cache_read_tokens, cache_creation_tokens from usage_events where cwd = ?',
        (cwd,),
    ):
        out.append({'at': at, 'model': model, 'tokens': i + o + cr + cw, 'usd': dollars(table, model, i, o, cr, cw)})
    claude = list(out)
    for at, model, provider, i, o, cr, cw in pi_calls(cwd):
        if any(abs(at - call['at']) < 2000 and call['model'] == model for call in claude):  # the same call, seen by both readers
            continue
        out.append({'at': at, 'model': model, 'tokens': i + o + cr + cw, 'usd': dollars(table, model, i, o, cr, cw)})
    return sorted(out, key=lambda call: call['at'])


# Runs ------------------------------------------------------------------------------------------------------------------------


def launched_models(path=None):
    """{panel id: model} from T-70's launch record, when it exists (pane/model_route.py); {} otherwise."""
    path = Path(path or os.environ.get('SF_WORKER_MODELS_LEDGER') or Path.home() / '.dsh' / 'state' / 'worker-models.jsonl')
    found = {}
    try:
        for line in path.read_text().splitlines():
            row = json.loads(line)
            if row.get('panel') and row.get('model'):
                found[row['panel']] = row['model']
    except (OSError, ValueError):
        return {}
    return found


def instances(panels, calls, ledger=None):
    """The step instances of one run, in creation order, each with its calls: {step, agent, at, tokens, usd, minutes, model}."""
    ledger = ledger or {}
    steps = []
    for panel in panels:
        found = TITLE.match(panel['title'])
        if found:
            steps.append({'agent': found.group(1), 'step': found.group(2), 'at': panel['created'], 'end': panel['updated'], 'panel': panel['id'],
                          'calls': []})  # fmt: skip
    steps.sort(key=lambda s: s['at'])
    for call in calls:
        owner = None
        for step in steps:
            if step['at'] <= call['at']:
                owner = step
            else:
                break
        if owner:
            owner['calls'].append(call)
    out = []
    for k, step in enumerate(steps):
        used = step.pop('calls')
        spent = {}
        for call in used:
            spent[call['model']] = spent.get(call['model'], 0.0) + call['usd']
        minutes = (
            sum(min(b['at'] - a['at'], IDLE_MS) for a, b in zip(used, used[1:])) / 60000
        )  # working time: a pause over 5 min is waiting
        model = ledger.get(step['panel']) or (max(spent, key=spent.get) if spent else None)
        out.append({'step': step['step'], 'agent': step['agent'], 'at': step['at'], 'end': step['end'], 'tokens': sum(c['tokens'] for c in used),
                    'usd': sum(c['usd'] for c in used), 'minutes': minutes, 'model': model, 'calls': len(used)})  # fmt: skip
    return out


def runs(profile, n=10, db=None, until_ms=None):
    """The last n runs of a profile (newest first), each with its step instances and its Rebase tabs."""
    own = db is None
    db = db or connect()
    table, ledger = prices(), launched_models()
    try:
        found = []
        for sid, name, path, created in db.execute(
            'select id, worktree_name, worktree_path, created_at from sessions where worktree_name like ? order by created_at desc',
            (profile + '%',),
        ):
            panels = [
                {'id': pid, 'title': title, 'created': ms(c), 'updated': ms(u or c)}
                for pid, title, c, u in db.execute(
                    'select id, title, created_at, updated_at from tool_panels where session_id = ? order by created_at', (sid,)
                )
            ]
            steps = instances(panels, calls_of(db, path, table), ledger)
            rebases = sum(1 for p in panels if REBASE.match(p['title']))
            if not steps or not any(item['calls'] for item in steps):  # no record of spend: not a run to measure
                continue
            if until_ms and steps[0]['at'] > until_ms:
                continue
            found.append({'id': sid, 'name': name, 'started': steps[0]['at'], 'steps': steps, 'rebases': rebases})
            if len(found) >= n:
                break
        return found
    finally:
        if own:
            db.close()


# Profiles --------------------------------------------------------------------------------------------------------------------


def profile_text(profile):
    return (PROFILES / f'{profile}.profile.yaml').read_text()


def flow(profile):
    """{step: {agent, run, edges: [(label, target)], budget, model}}: the flow section of a profile."""
    text = profile_text(profile)
    agents = {}
    for found in re.finditer(r'^  ([\w-]+):\n(?:    .*\n|\n)*?    runs: (\S+)', text.split('\nflow:', 1)[0], re.MULTILINE):
        agents[found.group(1)] = found.group(2)
    steps = {}
    for step, body in review_card.flow_steps(text).items():
        agent = re.search(r'\bagent:\s*([\w-]+)', body)
        budget = re.search(r'\bbudget:\s*\{\s*usd:\s*([\d.]+)\s*,\s*minutes:\s*([\d.]+)\s*\}', body)
        edges = [(label, target) for label, target in review_card.flow_map(body, 'outcomes').items()]
        edges += [(label, target) for label, target in review_card.flow_map(body, 'choices').items() if target in ('build',) or target]
        nxt = re.search(r'\bnext:\s*([\w-]+)', body)
        if nxt:
            edges.append(('', nxt.group(1)))
        steps[step] = {'agent': agent.group(1) if agent else None, 'edges': edges,
                       'budget': {'usd': float(budget.group(1)), 'minutes': float(budget.group(2))} if budget else None,
                       'model': agents.get(agent.group(1)) if agent else None}  # fmt: skip
    return steps


def is_opus(model):
    return 'opus' in str(model or '')


# Measures --------------------------------------------------------------------------------------------------------------------


def percentile(values, q):
    values = sorted(values)
    if not values:
        return 0.0
    k = (len(values) - 1) * q
    low = int(k)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (k - low)


def per_run_steps(run):
    """{step: {usd, minutes, tokens, count, model}} of one run: the instances of a step added together."""
    out = {}
    for item in run['steps']:
        row = out.setdefault(item['step'], {'usd': 0.0, 'minutes': 0.0, 'tokens': 0, 'count': 0, 'models': {}})
        row['usd'] += item['usd']
        row['minutes'] += item['minutes']
        row['tokens'] += item['tokens']
        row['count'] += 1
        if item['model']:
            row['models'][item['model']] = row['models'].get(item['model'], 0.0) + item['usd']
    return out


def ratio(measure, budget):
    if not budget:
        return 0.0
    parts = []
    if budget.get('usd'):
        parts.append(measure['usd'] / budget['usd'])
    if budget.get('minutes'):
        parts.append(measure['minutes'] / budget['minutes'])
    return max(parts) if parts else 0.0


def verdict(measure, budget):
    """within, over or far for a {usd, minutes} against a budget; '' when the step has none."""
    if not budget:
        return ''
    r = ratio(measure, budget)
    return 'far' if r >= FAR else 'over' if r > 1 else 'within'


def measure(profile, n=10, db=None, run_list=None):
    """The measures of every step of a profile over its last n runs."""
    run_list = run_list if run_list is not None else runs(profile, n, db)
    shape = flow(profile)
    per = [per_run_steps(run) for run in run_list]
    names = []
    for run in per:
        names += [s for s in run if s not in names]
    total = sum(row['usd'] for run in per for row in run.values()) or 0.0
    steps = {}
    for name in names:
        rows = [run[name] for run in per if name in run]
        usd = [r['usd'] for r in rows]
        mins = [r['minutes'] for r in rows]
        models = {}
        for r in rows:
            for model, spent in r['models'].items():
                models[model] = models.get(model, 0.0) + spent
        info = shape.get(name, {})
        mean = {'usd': sum(usd) / len(rows), 'minutes': sum(mins) / len(rows)}
        steps[name] = {
            'runs_with_step': len(rows), 'tokens': sum(r['tokens'] for r in rows), 'usd': round(sum(usd), 4),
            'mean_usd': round(mean['usd'], 4), 'mean_minutes': round(mean['minutes'], 2), 'p75_usd': round(percentile(usd, 0.75), 4),
            'p75_minutes': round(percentile(mins, 0.75), 2), 'reruns': sum(max(0, r['count'] - 1) for r in rows),
            'rerun_runs': sum(1 for r in rows if r['count'] > 1), 'share': round(sum(usd) / total, 4) if total else 0.0,
            'model': max(models, key=models.get) if models else info.get('model'), 'agent': info.get('agent'),
            'budget': info.get('budget'), 'class': verdict(mean, info.get('budget')),
        }  # fmt: skip
    repeats = repeat_edges(run_list)
    report = {'profile': profile, 'runs': len(run_list), 'run_ids': [r['id'] for r in run_list], 'total_usd': round(total, 4),
              'steps': steps, 'repeats': repeats}  # fmt: skip
    report['marks'] = marks(report)
    return report


def repeat_edges(run_list):
    """Hand-offs that repeat, counted over the window: send-back (a build that follows a review), rebase (Rebase tabs), rerun (a step
    that ran again, per step)."""
    send_back = rebase = 0
    rerun = {}
    for run in run_list:
        rebase += run['rebases']
        seen_review = False
        counts = {}
        for item in run['steps']:
            counts[item['step']] = counts.get(item['step'], 0) + 1
            if item['step'] in SEND_BACK_FROM:
                seen_review = True
            elif item['step'] == 'build' and seen_review:
                send_back += 1
        for step, count in counts.items():
            if count > 1:
                rerun[step] = rerun.get(step, 0) + count - 1
    out = []
    if send_back:
        out.append({'kind': 'send-back', 'from': 'review', 'to': 'build', 'count': send_back})
    if rebase:
        out.append({'kind': 'rebase', 'from': 'merge', 'to': 'build', 'count': rebase})
    out += [{'kind': 'rerun', 'from': step, 'to': step, 'count': count} for step, count in sorted(rerun.items())]
    return out


def marks(report):
    """The retro's improvement marks, from the numbers: {step: [text]}. Opus where Sonnet would do (an Opus step with a high cost share),
    reruns that repeat, and rebase churn (branches piling on the same files)."""
    found = {}
    runs_n = max(1, report['runs'])
    for name, row in report['steps'].items():
        if is_opus(row['model']) and row['share'] >= OPUS_SHARE:
            found.setdefault(name, []).append(f'Opus→Sonnet ({round(row["share"] * 100)}% of spend)')
        if row['reruns'] / runs_n >= RERUN_RATE:
            found.setdefault(name, []).append(f'reruns ×{row["reruns"]}')
    for edge in report['repeats']:
        if edge['kind'] == 'rebase':
            found.setdefault('merge', []).append(f'rebase churn ×{edge["count"]}')
    return found


# The graph -------------------------------------------------------------------------------------------------------------------


def nodes_of(shape, measured=()):
    keep = {name for name, info in shape.items() if info['agent']} | set(measured)
    if 'merge' in shape:
        keep.add('merge')
    return keep


def collapsed(shape, keep):
    """[(from, to, label)] joining the kept steps through the steps between them, the first label on the way kept."""
    edges, seen = [], set()
    for source in keep:
        if source not in shape:
            continue
        stack = [(target, label, {source}) for label, target in shape[source]['edges']]
        while stack:
            target, label, path = stack.pop()
            if target in keep and target != source:
                if (source, target) not in seen:
                    seen.add((source, target))
                    edges.append((source, target, label))
            elif target not in path and target in shape:
                stack += [(nxt_target, label or nxt_label, path | {target}) for nxt_label, nxt_target in shape[target]['edges']]
    return edges


def money(value):
    return f'${value:.2f}' if value < 10 else f'${value:.0f}'


def clock(minutes):
    return f'{minutes:.0f}m' if minutes < 90 else f'{minutes / 60:.1f}h'


def short_model(model):
    found = re.search(r'(opus|sonnet|haiku|fable|gpt)', str(model or ''))
    return found.group(1) if found else (str(model or '')[:8] or 'n/a')


def mermaid(profile, report=None):
    """The graph of a profile as a Mermaid flowchart. Plain (no report): its agent steps and their hand-offs. With a report: each node
    carries `$ · minutes · model`, a budget class (within, over, far) and its improvement marks, and the repeating hand-offs are
    drawn as extra edges labelled `kind ×N`."""
    shape = flow(profile)
    steps = (report or {}).get('steps', {})
    keep = nodes_of(shape, [s for s in steps if s in shape])
    order = ['start'] + [s for s in shape if s in keep]
    lines = ['flowchart TD']
    names = {}
    for step in order:
        if step == 'start':
            continue
        label = step
        cls = ''
        if report and step in steps:
            row = steps[step]
            sub = f'{money(row["mean_usd"])} · {clock(row["mean_minutes"])} · {short_model(row["model"])}'
            if row['reruns']:
                sub += f' · ↻{row["reruns"]}'
            label = f'{step}<br/>{sub}'
            for mark in (report['marks'].get(step) or [])[:1]:
                label += f'<br/>#{mark}'
            cls = row['class']
        elif report and report['marks'].get(step):
            label = f'{step}<br/> <br/>#{report["marks"][step][0]}'
        names[step] = re.sub(r'[^\w-]', '_', step)
        lines.append(f'  {names[step]}["{label}"]' + (f':::{cls}' if cls else ''))
    first = None
    text = profile_text(profile)
    found = re.search(r'^flow:\n  start:\s*([\w-]+)', text, re.MULTILINE)
    if found:
        first = found.group(1)
    edges = collapsed({**shape, 'start': {'agent': None, 'edges': [('', first)] if first else []}}, keep | {'start'})
    drawn_edges = {(a, b): label for a, b, label in edges if a != 'start' and a in names and b in names}
    for edge in (report or {}).get('repeats', []):  # a hand-off that repeats rides on its edge (archify keeps one edge per pair)
        pair = (edge['from'], edge['to'])
        if pair[0] != pair[1] and pair[0] in names and pair[1] in names:
            note = f'{edge["kind"]} ×{edge["count"]}'
            drawn_edges[pair] = f'{drawn_edges[pair]} · {note}' if drawn_edges.get(pair) else note
    for (source, target), label in drawn_edges.items():
        lines.append(f'  {names[source]} -->' + (f'|{label}|' if label else '') + f' {names[target]}')
    lines += ['  classDef within fill:#14532d,stroke:#4ade80,color:#fff', '  classDef over fill:#78350f,stroke:#fbbf24,color:#fff',
              '  classDef far fill:#7f1d1d,stroke:#f87171,color:#fff']  # fmt: skip
    return '\n'.join(lines)


def drawn(profile, report=None, command=None):
    """{title, source, animated}: the graph and archify's finalized page of it ('' when archify is missing or refuses it)."""
    source = mermaid(profile, report)
    title = f'{profile}: ' + ('measured over the last ' + str(report['runs']) + ' runs' if report else 'today')
    return {'title': title, 'source': source, 'animated': archify_graph.animate({'title': title, 'source': source}, command)}


# Budgets and the alert -------------------------------------------------------------------------------------------------------


def suggested_budgets(report):
    """{step: {usd, minutes}}: the p75 of each step that ran in the window, rounded up to a tidy number."""
    out = {}
    for name, row in report['steps'].items():
        if row['agent'] or row['model']:
            if row['p75_usd'] > 0 or row['p75_minutes'] > 0:
                out[name] = {'usd': tidy(row['p75_usd'], 0.5), 'minutes': tidy(row['p75_minutes'], 5)}
    return out


def tidy(value, unit):
    return max(unit, round(-(-value // unit) * unit, 2))


def over_budget(run, shape, since=0):
    """[{step, usd, minutes, budget, class}] of the steps in one run that are over their budget (the run's own totals), counting only
    steps that have a tab ending at or after `since` (ms): a step that reports after the check was installed."""
    out = []
    live = {item['step'] for item in run['steps'] if item['end'] >= since}
    for step, row in per_run_steps(run).items():
        if step not in live:
            continue
        budget = (shape.get(step) or {}).get('budget')
        state = verdict(row, budget)
        if state in ('over', 'far'):
            out.append({'step': step, 'usd': round(row['usd'], 2), 'minutes': round(row['minutes'], 1), 'budget': budget, 'class': state})
    return out


CHOICES = (
    ('look', 'Open the run and check why this step overspent', 'Its tab and the model calls show where the spend went.'),
    ('raise', "Raise the step's budget to what it cost", "The profile's budget for this step moves up; nothing runs."),
    ('leave', 'Leave it: this run was a one-off', 'No change; the same step in another run raises its own card.'),
)


def alert_key(run_id, step):
    return f'over-budget:{run_id}:{step}'


def alert_card(run, item):
    budget = item['budget']
    why = (f'Step {item["step"]} of {run["name"]} cost ${item["usd"]} over {item["minutes"]} min against a budget of '
           f'${budget["usd"]} and {budget["minutes"]} min ({"twice or more" if item["class"] == "far" else "over"}).')  # fmt: skip
    built = [
        {'key': k, 'label': pane_choices.recommend(label) if i == 0 else label, 'detail': d} for i, (k, label, d) in enumerate(CHOICES)
    ]
    built[0]['recommended'] = True
    return {'kind': 'budget', 'title': cards.short(f'Over budget: {item["step"]} in {run["name"][-40:]}'), 'why': why, 'choices': built}


SINCE_KEY = '_since:over-budget'  # the ledger's mark: the time the check first ran; earlier steps are never carded


def since_mark(at=None):
    """The ms the check first ran: seeded to now by the first call, then kept in the ledger (next_work's file)."""
    with next_work.ledger() as entries:
        mark = entries.get(SINCE_KEY)
        if mark is None:
            mark = entries[SINCE_KEY] = {'title': 'over-budget check installed', 'state': 'mark', 'at': at or now_ms()}
        return int(mark['at'])


def alert(run, item, folder=None):
    """Posts the over-budget card of one (run, step) once, without waiting for the answer: the ledger says `asked` before anything is
    posted (so a second check, a restart or a second process posts nothing), and a detached child (`step_measures.py post`) does the
    notify call and records the answer. A keeper pass never waits on the person. Returns {'posted', 'pid'}."""
    import subprocess

    the_card = alert_card(run, item)
    key = alert_key(run['id'], item['step'])
    with next_work.ledger() as entries:
        if key in entries:
            return {'posted': False, 'key': entries[key].get('answer') or ''}
        entries[key] = {'title': the_card['title'], 'state': 'asked', 'answer': ''}
    folder = Path(folder or os.environ.get('PANE_SCRATCH_DIR') or Path.cwd() / '.pane' / 'scratch')
    child = subprocess.Popen(
        [sys.executable, str(Path(__file__).resolve()), 'post', key, json.dumps(the_card), str(folder)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
    )  # fmt: skip
    return {'posted': True, 'pid': child.pid}


def post_card(key, the_card, folder):
    """The detached child's work: the notify call (which waits for the person), then the answer in the ledger. A card that reached
    nobody leaves no entry, so the next check posts it again."""
    try:
        result, via = review_card.ask_choices(the_card, folder, status_name='over-budget-status.json')
    except cards.Asked:
        return 0  # a bare Pane's blocked report is the card; the ledger already says asked
    except (cards.Unavailable, cards.Refused):
        with next_work.ledger() as entries:
            entries.pop(key, None)
        return 1
    with next_work.ledger() as entries:
        entries[key] = {'title': the_card['title'], 'state': 'answered', 'answer': review_card.answer_key(the_card, result), 'via': via}
    return 0


def check(profile, hours=24, db=None, folder=None, post=alert):
    """Posts a card for each step over its budget that ended after the check was first run, in runs that started in the last `hours`
    hours. The first call seeds that mark to now and posts nothing. Returns [{run, step, posted}]."""
    shape = flow(profile)
    mark = since_mark()
    since = now_ms() - int(hours * 3600 * 1000)
    out = []
    for run in runs(profile, 50, db):
        if run['started'] < since:
            continue
        for item in over_budget(run, shape, mark):
            got = post(run, item, folder)
            out.append({'run': run['name'], 'step': item['step'], 'posted': bool(got.get('posted'))})
    return out


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog='step-measures', description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest='command', required=True)
    posting = sub.add_parser('post')
    for field in ('key', 'card', 'folder'):
        posting.add_argument(field)
    for name in ('measure', 'budgets', 'graph', 'check'):
        one = sub.add_parser(name)
        one.add_argument('profile', nargs='?', default='sf-matt-ticket')
        one.add_argument('--runs', type=int, default=10)
        one.add_argument('--hours', type=float, default=24)
        one.add_argument('--plain', action='store_true')
    args = parser.parse_args(argv)
    if args.command == 'post':
        return post_card(args.key, json.loads(args.card), Path(args.folder))
    if args.command == 'check':
        print(json.dumps(check(args.profile, args.hours), indent=1))
        return 0
    report = measure(args.profile, args.runs)
    if args.command == 'budgets':
        print(json.dumps(suggested_budgets(report), indent=1))
    elif args.command == 'graph':
        print(mermaid(args.profile, None if args.plain else report))
    else:
        print(json.dumps(report, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
