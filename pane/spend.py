"""The spend ledger and budget cards (owner, 2026-11-27, T-72, control 3 of the sf spend retro): what each Pane Session spent per day,
at list price, read from the session files of Pi and Claude Code, and one card at 50%, 80% and 100% of its day's budget. Nothing
here stops, pauses or refuses work: a card is the whole action, and its answers are suggestions.

    calls(since, pi_dir, claude_dir, prices) -> [call]     every billed call since `since` (epoch s): {at, src, file, cwd, model, usd}.
                                                           Pi: its own `cost.total` where present, else the list price; the one Pi reader is
                                                           libexec/pi-cost (`billed_at`). Claude Code: one call per (message id, request id),
                                                           priced from ~/.pane/openrouter-prices.json (a 1 h cache write costs 2x input, as
                                                           the retro scripts price it). A file with no readable calls is skipped
    owners(panes, sessions) -> resolve(cwd)                the Session and worker a cwd belongs to: a Session folder under ~/.pane/sessions is
                                                           that Session's orchestrator; a cwd inside a Pane's worktree is that Pane's worker
                                                           (name = the Pane's name), in the Session whose associations hold the Pane; else
                                                           the Session NO_SESSION
    day_of(at, tz) -> 'YYYY-MM-DD'                         the day a call falls on in `tz` (default Asia/Ho_Chi_Minh, ICT, pane/limits.json)
    ledger(calls, resolve, day, tz, until) -> {session: {name, total, workers: [{worker, model, models, usd}]}}
                                                           per Session for one day, workers by cost, `until` (epoch s) cuts the day for a replay
    ledger_json(...) -> str                                that ledger as stable JSON (sorted keys, 6 decimals): what T-73's per-step graph reads
    budget_for(session, day, cfg, state) -> usd            pane/limits.json spend.budget_usd (default 150), a per-Session value (by id or name),
                                                           or the day's override a card answer wrote
    check(ledger, day, cfg, state) -> [card]               each Session that crossed 50%, 80% or 100% of its budget and has not had that
                                                           threshold's card today: one card (the highest newly crossed; the lower ones count as
                                                           posted), with the top 3 workers and answers keeping pane/choices.py (one recommended)
    run_once(...) -> report                                the pass: ledger, check, post the cards through `post`, keep the posted thresholds in
                                                           the state file (one per Session per day). A rerun posts nothing new

The card goes through pane/cards.py (card_dedup: one open card per question per Session). Parses on Python 3.9.
"""

import glob
import importlib.machinery
import importlib.util
import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import choices as pane_choices

HERE = Path(__file__).resolve().parent
LIMITS = HERE / 'limits.json'
NO_SESSION = '(no Session)'
ORCHESTRATOR = 'orchestrator'
DEFAULT_TZ = 'Asia/Ho_Chi_Minh'
SESSION_DIR = re.compile(r'/\.pane/sessions/(__orchestration_session_[0-9a-f-]+__)')
NEW_SESSION_WORD = 'Session'


def home():
    return Path(os.environ.get('HOME') or Path.home())


def load_limits(path=LIMITS):
    try:
        found = (json.loads(Path(path).read_text()) or {}).get('spend') or {}
    except (OSError, ValueError):
        found = {}
    return {'budget_usd': 150, 'thresholds': [0.5, 0.8, 1.0], 'timezone': DEFAULT_TZ, 'per_session': {}, **found}


def tzinfo(name):
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except Exception:  # no tz database: ICT has no daylight saving, a fixed +7 is right
        return timezone(timedelta(hours=7)) if name == DEFAULT_TZ else timezone.utc


def day_of(at, tz=DEFAULT_TZ):
    return datetime.fromtimestamp(at, tzinfo(tz)).strftime('%Y-%m-%d')


def day_start(day, tz=DEFAULT_TZ):
    return datetime.strptime(day, '%Y-%m-%d').replace(tzinfo=tzinfo(tz)).timestamp()


# Prices and the two session-file readers ------------------------------------------------------------------------------------------


def load_prices(path=None):
    path = Path(path) if path else home() / '.pane' / 'openrouter-prices.json'
    try:
        return {m['model']: m for m in json.loads(path.read_text()).get('models') or []}
    except (OSError, ValueError):
        return {}


def price_of(model, prices):
    if not model:
        return None
    return prices.get(re.sub(r'-(\d)-(\d)$', r'-\1.\2', model)) or prices.get(model)


def list_price(model, prices, inp, out, cache_read, cache_write, cache_write_1h=0):
    """List-price dollars of one call; a 1 h cache write costs 2x the input price. 0.0 for a model with no price."""
    p = price_of(model, prices)
    if not p:
        return 0.0
    one_hour = min(cache_write_1h, cache_write)
    return (
        inp * p['inputPerMTok'] + out * p['outputPerMTok'] + cache_read * p['cacheReadPerMTok']
        + (cache_write - one_hour) * p['cacheWritePerMTok'] + one_hour * 2 * p['inputPerMTok']
    ) / 1e6  # fmt: skip


def epoch(iso):
    try:
        return datetime.fromisoformat(str(iso).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def pi_cost_module():
    loader = importlib.machinery.SourceFileLoader('pi_cost_for_spend', str(HERE.parent / 'libexec' / 'pi-cost'))
    module = importlib.util.module_from_spec(importlib.util.spec_from_loader('pi_cost_for_spend', loader))
    loader.exec_module(module)
    return module


def pi_calls(pi_dir, since, prices):
    reader = pi_cost_module()
    found = []
    for path in sorted(glob.glob(str(Path(pi_dir) / '*' / '*.jsonl'))):
        if os.path.getmtime(path) < since:
            continue
        try:
            parsed, _partial = reader.entries(Path(path))
        except (reader.Unreadable, OSError):
            continue
        cwd = next((e.get('cwd') for e in parsed if e.get('type') == 'session'), None)
        for stamp, model, _provider, _source, usage in reader.billed_at(parsed):
            at = epoch(stamp)
            if at is None or at < since:
                continue
            own = float((usage.get('cost') or {}).get('total') or 0) if isinstance(usage.get('cost'), dict) else 0.0
            usd = own or list_price(model, prices, usage.get('input') or 0, usage.get('output') or 0, usage.get('cacheRead') or 0,
                                    usage.get('cacheWrite') or 0, usage.get('cacheWrite1h') or 0)  # fmt: skip
            found.append({'at': at, 'src': 'pi', 'file': path, 'cwd': cwd, 'model': model, 'usd': usd})
    return found


def claude_calls(claude_dir, since, prices):
    found, seen = [], set()
    files = glob.glob(str(Path(claude_dir) / '*' / '*.jsonl')) + glob.glob(str(Path(claude_dir) / '*' / '*' / 'subagents' / '*.jsonl'))
    for path in sorted(files):
        if os.path.getmtime(path) < since:
            continue
        cwd = None
        try:
            lines = Path(path).read_text(errors='replace').splitlines()
        except OSError:
            continue
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            cwd = cwd or d.get('cwd')
            message = d.get('message') if isinstance(d.get('message'), dict) else {}
            if d.get('type') != 'assistant' or not message.get('usage') or message.get('model') == '<synthetic>':
                continue
            key = (message.get('id'), d.get('requestId'))
            if key in seen:
                continue
            seen.add(key)
            at = epoch(d.get('timestamp'))
            if at is None or at < since:
                continue
            u = message['usage']
            usd = list_price(message.get('model'), prices, u.get('input_tokens') or 0, u.get('output_tokens') or 0,
                             u.get('cache_read_input_tokens') or 0, u.get('cache_creation_input_tokens') or 0,
                             (u.get('cache_creation') or {}).get('ephemeral_1h_input_tokens') or 0)  # fmt: skip
            found.append({'at': at, 'src': 'cc', 'file': path, 'cwd': cwd or d.get('cwd'), 'model': message.get('model'), 'usd': usd})
    return found


def calls(since, pi_dir=None, claude_dir=None, prices=None):
    prices = load_prices() if prices is None else prices
    pi_dir = (
        pi_dir
        or os.environ.get('PI_CODING_AGENT_DIR')
        and Path(os.environ['PI_CODING_AGENT_DIR']) / 'sessions'
        or home() / '.pi/agent/sessions'
    )
    claude_dir = claude_dir or home() / '.claude' / 'projects'
    return pi_calls(pi_dir, since, prices) + claude_calls(claude_dir, since, prices)


# Who spent it: cwd -> worktree -> Pane -> Session -----------------------------------------------------------------------------------


def owners(panes, sessions):
    """resolve(cwd) -> (session id, session name, worker). `sessions` is orchestration-sessions.json's `sessions`."""
    names = {s['id']: s.get('name') or s['id'] for s in sessions}
    held = {}
    for s in sessions:
        for a in s.get('associations') or []:
            held.setdefault(a.get('paneId'), s['id'])
    trees = sorted(((p.get('worktreePath') or '').rstrip('/'), p) for p in panes or [] if p.get('worktreePath'))
    trees.sort(key=lambda t: -len(t[0]))

    def resolve(cwd):
        cwd = (cwd or '').rstrip('/')
        found = SESSION_DIR.search(cwd)
        if found:
            return found.group(1), names.get(found.group(1), found.group(1)), ORCHESTRATOR
        for tree, pane in trees:
            if cwd == tree or cwd.startswith(tree + '/'):
                session = held.get(pane.get('id') or pane.get('paneId'))
                return (session, names.get(session, session), pane.get('name') or tree.rsplit('/', 1)[-1]) if session else (
                    NO_SESSION, NO_SESSION, pane.get('name') or tree.rsplit('/', 1)[-1])  # fmt: skip
        return NO_SESSION, NO_SESSION, (cwd.rsplit('/', 1)[-1] if cwd else '?')

    return resolve


def ledger(found, resolve, day, tz=DEFAULT_TZ, until=None):
    """{session id: {name, total, workers: [{worker, model, models, usd}]}} for the calls that fall on `day` (up to `until`)."""
    per = {}
    for call in found:
        if day_of(call['at'], tz) != day or (until is not None and call['at'] > until):
            continue
        session, name, worker = resolve(call['cwd'])
        row = per.setdefault(session, {'name': name, 'total': 0.0, 'by': {}})
        w = row['by'].setdefault(worker, {'usd': 0.0, 'models': {}})
        w['usd'] += call['usd']
        w['models'][call['model']] = w['models'].get(call['model'], 0.0) + call['usd']
        row['total'] += call['usd']
    out = {}
    for session, row in per.items():
        workers = [{'worker': name, 'model': max(w['models'], key=w['models'].get), 'models': {m: round(v, 6) for m, v in sorted(w['models'].items())},
                    'usd': round(w['usd'], 6)} for name, w in row['by'].items()]  # fmt: skip
        workers.sort(key=lambda w: (-w['usd'], w['worker']))
        out[session] = {'name': row['name'], 'total': round(row['total'], 6), 'workers': workers}
    return out


def ledger_json(found, resolve, day, tz=DEFAULT_TZ, until=None):
    """The stable output T-73 reads: {day, tz, sessions: {id: {name, total, workers: [...]}}}, sorted keys."""
    return json.dumps({'day': day, 'tz': tz, 'sessions': ledger(found, resolve, day, tz, until)}, sort_keys=True, indent=1)


# Budgets and cards ------------------------------------------------------------------------------------------------------------------


def budget_for(session, name, day, cfg, state):
    override = ((state.get('budgets') or {}).get(day) or {}).get(session)
    if override:
        return float(override)
    per = cfg.get('per_session') or {}
    return float(per.get(session) or per.get(name) or cfg['budget_usd'])


def money(x):
    return f'${x:,.0f}' if abs(x - round(x)) < 0.005 else f'${x:,.2f}'


def card_for(session, row, budget, threshold, day):
    """The card text for one Session crossing `threshold`: title, why (spend, budget, top 3 workers) and 3 to 5 answers, one recommended."""
    total, top = row['total'], row['workers'][:3]
    percent = int(round(threshold * 100))
    title = (
        f'{row["name"]}: {money(total)} of {money(budget)} today ({percent}%)'
        if threshold < 1
        else f'{row["name"]} is over its {money(budget)} budget today: {money(total)}'
    )
    workers = '; '.join(f'{w["worker"]} {money(w["usd"])} ({w["model"]})' for w in top)
    why = f'{day} (Asia/Ho_Chi_Minh), list price. Top workers: {workers}. Nothing is stopped; these are suggestions.'
    lead = top[0]
    on_sonnet = 'sonnet' in str(lead['model']).lower() or 'haiku' in str(lead['model']).lower()
    raised = round(budget * 1.5)
    options = [
        {'label': f'Switch {lead["worker"]} to Sonnet', 'detail': f'{lead["worker"]} spent {money(lead["usd"])} on {lead["model"]}; Sonnet costs about a third of Opus per token'},
        {'label': "Hold new workers until tomorrow", 'detail': 'Start nothing new for this Session today; running workers carry on'},
        {'label': f"Raise today's budget to {money(raised)}", 'detail': f'The next card for this Session comes at 50% of {money(raised)}, not of {money(budget)}'},
        {'label': 'Keep going, no change', 'detail': 'Nothing changes; the next card comes at the next threshold'},
    ]  # fmt: skip
    if threshold >= 1.0:
        pick = 1
    elif on_sonnet:
        pick = 3
    else:
        pick = 0
    options = [dict(o, recommended=True) if i == pick else o for i, o in enumerate(options)]
    pane_choices.check(options, title)
    return {'session': session, 'threshold': threshold, 'title': pane_choices.short(title, 150), 'why': why, 'choices': options, 'spend': round(total, 2),
            'budget': budget, 'top': [{'worker': w['worker'], 'usd': w['usd'], 'model': w['model']} for w in top]}  # fmt: skip


def check(led, day, cfg, state):
    """The cards due now: one per Session whose spend crossed a threshold of its budget that has no card yet today."""
    due = []
    posted = (state.get('posted') or {}).get(day) or {}
    for session, row in sorted(led.items()):
        if session == NO_SESSION:
            continue
        budget = budget_for(session, row['name'], day, cfg, state)
        crossed = [t for t in sorted(cfg['thresholds']) if round(row['total'], 6) >= round(t * budget, 6)]
        fresh = [t for t in crossed if t not in (posted.get(session) or [])]
        if fresh:
            due.append(card_for(session, row, budget, max(fresh), day) | {'crossed': fresh})
    return due


def mark(state, day, card):
    posted = state.setdefault('posted', {}).setdefault(day, {})
    posted[card['session']] = sorted(set(posted.get(card['session'], [])) | set(card['crossed']))
    state['posted'] = {d: v for d, v in state['posted'].items() if d >= day}  # only today is ever read


def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def save_state(path, state):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(state, indent=1, sort_keys=True))


def run_once(found, resolve, post, state_path, now=None, cfg=None, dry_run=False):
    """One pass at `now`: the day's ledger up to now, the cards due, each posted once. `post(card)` returns True when the card went out
    (it is then marked posted); a False leaves it for the next pass. Returns {day, ledger, due, posted}."""
    now = time.time() if now is None else now
    cfg = cfg or load_limits()
    day = day_of(now, cfg['timezone'])
    state = load_state(state_path)
    led = ledger(found, resolve, day, cfg['timezone'], until=now)
    due = check(led, day, cfg, state)
    sent = []
    for card in due:
        if dry_run:
            continue
        if post(card):
            mark(state, day, card)
            sent.append(card)
    if sent:
        save_state(state_path, state)
    return {'day': day, 'ledger': led, 'due': due, 'posted': sent}


def raise_budget(state_path, day, session, usd):
    state = load_state(state_path)
    state.setdefault('budgets', {}).setdefault(day, {})[session] = usd
    save_state(state_path, state)
