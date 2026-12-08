"""The weekly metrics page (#652; owner, 6 Dec 2026, round 2): once a week the dispatcher reads every task it moved in the last seven days
(dispatcher/metrics.py), writes one page in grill style (review/grill.css) with the table per repo and the week's three biggest time or
cost problems, files each problem as a step:grill issue in the factory's repo with its numbers as the facts (the design session that
starts on it judges the cause and proposes the fix: the dispatcher makes no model call), and opens the page in Chrome in the background.
The ask server serves it at /weekly, with an Open in Orca button. A problem filed in the last four weeks is not filed again."""
from __future__ import annotations

import html
import json
import sys
import time
from pathlib import Path
from typing import Callable, Optional

from . import judge as judgemod, metrics

WEEK = 7 * 24 * 3600
REFILE_AFTER = 4 * WEEK
ROOT = Path(__file__).resolve().parent.parent
FIELDS = 'number,title,body,labels,comments,createdAt,closedAt,updatedAt'
PART_WORDS = {'agent': 'agent working', 'owner': 'waiting on the owner', 'machine': 'waiting on a machine', 'spend': 'spend'}


class Cache:
    """What GitHub cannot change any more, kept between runs (owner, 7 Dec 2026: `metrics --since 24h` made 586 gh calls one after
    another, 400 s): an issue's label history keyed by its updatedAt, a merged PR's size, commits and first CI result keyed by the PR.
    <state>/state/metrics-cache.json; a key without a stamp is never cached."""

    def __init__(self, state=None):
        self.path = Path(state) / 'state' / 'metrics-cache.json' if state else None
        try:
            self.data = json.loads(self.path.read_text()) if self.path else {}
        except (OSError, ValueError):
            self.data = {}
        self.dirty = False

    def get(self, key, make):
        if key is None or self.path is None:
            return make()
        if key in self.data:
            return self.data[key]
        value = make()      # threads may read the same key twice; the answer is the same, so the last write wins harmlessly
        self.data[key] = value
        self.dirty = True
        return value

    def save(self):
        if self.path and self.dirty:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.data))
            tmp.replace(self.path)


def folder(state) -> Path:
    return Path(state) / 'weekly'


def due(state, now: float) -> bool:
    try:
        return now - float((folder(state) / 'stamp').read_text()) >= WEEK
    except (OSError, ValueError):
        return True


def _gh():
    from .ledger import gh
    return gh


def label_events(repo: str, number: int, gh=None) -> list:
    """The issue's label history from its timeline: [{'at', 'event': 'labeled'|'unlabeled', 'label'}], oldest first (sf#739)."""
    gh = gh or _gh()
    got = gh('api', '--paginate', f'repos/{repo}/issues/{number}/timeline?per_page=100', '--jq',
             '.[] | select(.event == "labeled" or .event == "unlabeled") | {at: .created_at, event: .event, label: .label.name}')
    return [json.loads(line) for line in (got or '').splitlines() if line.strip()]


def issues(repo: str, since: float, gh=None, cache: Optional['Cache'] = None) -> list:
    """The dispatcher's tasks in `repo` touched since `since`, open or closed, with each comment's time and the issue's label history
    (`labelEvents`; left out when the timeline cannot be read, and the task is then counted from its opening). The timelines are read
    in parallel and kept by the issue's updatedAt (Cache)."""
    from concurrent.futures import ThreadPoolExecutor
    gh = gh or _gh()
    cache = cache or Cache()
    day = time.strftime('%Y-%m-%d', time.gmtime(since))
    argv = ('issue', 'list', '-R', repo, '--state', 'all', '--limit', '300', '--search', f'updated:>={day}', '--json', FIELDS)
    for attempt in range(3):        # GitHub answers a big list with a 502 now and then (7 Dec 2026): try twice more before leaving the repo out
        try:
            got = json.loads(gh(*argv) or '[]')
            break
        except Exception:       # noqa: BLE001
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))
    tasks = [i for i in got if any(l['name'].startswith('step:') for l in i.get('labels') or [])]

    def timeline(i):
        key = f'events|{repo}#{i["number"]}|{i["updatedAt"]}' if i.get('updatedAt') else None
        try:
            return cache.get(key, lambda: label_events(repo, i['number'], gh))
        except Exception as err:        # noqa: BLE001 - an unreadable timeline counts the task from its opening, never drops it
            print(f'dispatch: weekly: {repo}#{i["number"]} timeline: {str(err)[:200]}', flush=True)
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        events = list(pool.map(timeline, tasks))
    return [dict(i, repo=repo, **({'labelEvents': e} if e is not None else {})) for i, e in zip(tasks, events)]


def trackers(found: list) -> set:
    """Ids of the trackers among the issues read (ledger.trackers: the workers block says so, or its tickets name it as parent)."""
    from types import SimpleNamespace
    from .ledger import parse_block, trackers as ledger_trackers
    tasks = [SimpleNamespace(id=f'{i["repo"]}#{i["number"]}', repo=i['repo'], number=i['number'], title=i.get('title') or '',
                             body=i.get('body') or '', artifacts=parse_block(i.get('comments') or [])[1]) for i in found]
    return ledger_trackers(tasks)


def wakeups(state) -> list:
    try:
        lines = (Path(state) / 'state' / 'wakeups.jsonl').read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get('kind') in ('start', 'resume'):
            out.append(row)
    return out


def pr_size(repo: str, pr: str, small_max: int, gh=None) -> Optional[str]:
    gh = gh or _gh()
    try:
        got = json.loads(gh('pr', 'view', str(pr), '-R', repo, '--json', 'additions,deletions') or '{}')
    except Exception:       # noqa: BLE001 - a PR that cannot be read has no size; the table leaves it out
        return None
    return 'small' if got.get('additions', 0) + got.get('deletions', 0) <= small_max else 'big'


def pr_commits(repo: str, pr: str, gh=None) -> list:
    """The PR's commits with their parents (a merge is told by its two parents, metrics.owner_commits), in gh pr view's field names."""
    gh = gh or _gh()
    try:
        got = json.loads(gh('api', f'repos/{repo}/pulls/{pr}/commits?per_page=100') or '[]')
    except Exception:       # noqa: BLE001 - an unreadable PR has no commits to judge
        return []
    out = []
    for c in got if isinstance(got, list) else []:
        message = (c.get('commit') or {}).get('message') or ''
        headline, _, body = message.partition('\n')
        out.append({'oid': c.get('sha'), 'messageHeadline': headline, 'messageBody': body.strip('\n'), 'parents': c.get('parents') or []})
    return out


def first_push_green(repo: str, pr: str, gh=None, commits=None) -> Optional[bool]:
    """Whether CI passed on the PR's first pushed commit that has checks; None when no commit has any."""
    gh = gh or _gh()
    try:
        commits = pr_commits(repo, pr, gh) if commits is None else commits
        for c in commits:
            runs = json.loads(gh('api', f'repos/{repo}/commits/{c["oid"]}/check-runs', '--jq', '[.check_runs[] | .conclusion]') or '[]')
            if runs:
                return all(r in ('success', 'neutral', 'skipped') for r in runs)
    except Exception:       # noqa: BLE001
        return None
    return None


def failed_runs(home_repo: str, since: float, gh=None) -> dict:
    """Failed runs by cause: the `fix` issues the dispatcher filed (dispatcher/fixes.py) in the window, counted by title."""
    gh = gh or _gh()
    day = time.strftime('%Y-%m-%d', time.gmtime(since))
    try:
        got = json.loads(gh('issue', 'list', '-R', home_repo, '--state', 'all', '--label', 'fix', '--limit', '200', '--search',
                            f'created:>={day}', '--json', 'title') or '[]')
    except Exception:       # noqa: BLE001
        return {}
    out = {}
    for i in got:
        cause = i['title'][len('Fix: '):] if i['title'].startswith('Fix: ') else i['title']
        out[cause] = out.get(cause, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))


def gather(config, state, now: float, gh=None, small_max: int = 150, window: float = WEEK, spend_read=None) -> dict:
    """Everything the page shows, for the window (a week) ending `now`."""
    from . import outcome, route
    since = now - window
    gates = {s.name: s.gate for s in config.steps if s.kind == 'owner-gate'}
    rows = wakeups(state)
    facts = []
    from concurrent.futures import ThreadPoolExecutor
    cache = Cache(state if gh is None else None)        # a test's fake gh is never cached
    merged_prs = []
    def read_repo(repo):
        try:
            return issues(repo, since, gh, cache)
        except Exception as err:        # noqa: BLE001 - one unreadable repo leaves its row out, never the page
            print(f'dispatch: weekly: {repo}: {str(err)[:200]}', file=sys.stderr, flush=True)   # stdout is `dispatch metrics`' JSON
            return None
    with ThreadPoolExecutor(max_workers=4) as pool:
        per_repo = list(pool.map(read_repo, config.repos))
    closed_issues = []
    for repo, found in zip(config.repos, per_repo):
        if found is None:
            continue
        closed_issues += found
        tracking = trackers(found)
        for issue in found:
            f = metrics.task_facts(issue, gates, [r for r in rows if r.get('task') == f'{repo}#{issue["number"]}'], now=now,
                                   trackers=tracking)
            if f.get('merged') is not None and since <= f['merged'] < now and f.get('pr'):
                merged_prs.append((repo, f))
            facts.append(f)

    def pr_facts(item):     # a merged PR never changes: its size, commits and first CI result are read once (Cache)
        repo, f = item
        def read():
            commits = pr_commits(repo, f['pr'], gh)
            return {'size': pr_size(repo, f['pr'], small_max, gh), 'ci_first': first_push_green(repo, f['pr'], gh, commits),
                    'owner_commits': metrics.owner_commits(commits)}     # #662: autonomy leaves out a PR the owner committed to
        f.update(cache.get(f'pr|{repo}#{f["pr"]}|{small_max}', read))
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(pr_facts, merged_prs))
    cache.save()
    # each task's time in the week only: a visit that started before the week counts from the week's start
    week_facts = [dict(f, steps=[_trim(s, since, now) for s in f['steps'] if s['end'] > since]) for f in facts]
    table = metrics.repo_table(facts, since, now)
    for repo, row in table.items():
        merged = [o for o in outcome.load(state).values() if o.get('repo') == repo and since <= o.get('merged_at', 0) < now]
        row['outcomes'] = {k: sum(1 for o in merged if (o.get('outcome') or 'pending').split(' ', 1)[0] == k) for k in ('good', 'bad', 'pending')}
    machines = {}
    for f in week_facts:
        if not f.get('machine'):
            continue        # placed at its first build (ADR 0008); a task still in its grill has no machine yet
        m = machines.setdefault(f['machine'], {'agent': 0.0, 'machine': 0.0, 'tasks': 0})
        m['tasks'] += 1
        for s in f['steps']:
            m['agent'] += s['agent']
            m['machine'] += s['machine']
    routing = route.stats(Path(state), since)
    try:
        replay = json.loads((Path(state) / 'state' / 'route-replay.json').read_text())
    except (OSError, ValueError):
        replay = None
    spent = None
    if gh is None or spend_read is not None:     # every session on every machine (owner, 7 Dec 2026); a test passes its own reader
        from . import spend
        merged_ids = [f['id'] for f in facts if f.get('merged') is not None and since <= f['merged'] < now]
        closed = {f'{i["repo"]}#{i["number"]}': metrics.when(i["closedAt"]) for i in closed_issues if i.get('closedAt')}
        try:
            spent = spend.gather(config, since, now, merged_ids, closed, spend_read)
        except Exception as err:        # noqa: BLE001 - the spend section is left out, never the page
            print(f'dispatch: spend: {str(err)[:200]}', file=sys.stderr, flush=True)
    return {'since': since, 'until': now, 'table': table, 'problems': metrics.biggest(week_facts), 'machines': machines,
            'routing': routing, 'replay': replay, 'failed': failed_runs(config.home_repo, since, gh), 'spend': spent, 'facts': week_facts,
            'judge': judgemod.summary(Path(state), window, now, config.repos), 'judge_sample': getattr(config, 'judge_sample', 0)}     # #679: the sampled judge's labels per repo and its outliers


def _trim(span: dict, since: float, until: float) -> dict:
    """The part of a step visit inside the week: each part's own intervals clipped to the week (sf#739)."""
    clipped = {p: [(max(a, since), min(b, until)) for a, b in span['parts'][p] if b > since and a < until] for p in metrics.PARTS}
    return {**span, 'start': max(span['start'], since), 'end': min(span['end'], until), 'parts': clipped,
            **{p: sum(b - a for a, b in clipped[p]) for p in metrics.PARTS}}


def hours(seconds: float) -> str:
    return f'{seconds / 3600:.1f} h' if seconds >= 3600 else f'{seconds / 60:.0f} min'


def problem_text(p: dict, week: str) -> str:
    """The issue that carries a problem to a design session: its numbers are the facts."""
    what = (f'${p["value"]:.2f}, {p["share"]:.0%} of the week\'s ${p["total"]:.2f}' if p['part'] == 'spend'
            else f'{hours(p["value"])} {PART_WORDS[p["part"]]}, {p["share"]:.0%} of the week\'s {hours(p["total"])}')
    title = f'Weekly metrics: {p["step"]} in {p["repo"]} took {p["share"]:.0%} of the week\'s {"spend" if p["part"] == "spend" else "time"}'
    figure = (lambda v: f'${v:.2f}') if p['part'] == 'spend' else hours
    tasks = ''.join(f'\n- {t}: {figure(v)}' for t, v in p['tasks'][:10])
    return (f'{title}\n\nThe week to {week}: the {p["step"]} step in {p["repo"]} took {what} ({PART_WORDS[p["part"]]}). '
            f'The tasks behind it:{tasks}\n\nFind the cause from these numbers and the tasks\' sessions, then propose one fix that cuts '
            f'it, with the number it should move. Numbers from dispatcher/metrics.py; the weekly page is in the dispatcher\'s state '
            f'folder, weekly/{week}.html.')


def file_problems(state, problems: list, home_repo: str, week: str, now: float, file_change: Callable) -> list:
    """File each problem once in four weeks; returns the problems with their issue url."""
    path = folder(state) / 'filed.json'
    try:
        filed = json.loads(path.read_text())
    except (OSError, ValueError):
        filed = {}
    out = []
    for p in problems:
        key = f'{p["repo"]}|{p["step"]}|{p["part"]}'
        old = filed.get(key)
        if old and now - old['at'] < REFILE_AFTER:
            out.append({**p, 'url': old['url'], 'filed_before': True})
            continue
        got = file_change(state, home_repo, problem_text(p, week), 'metrics weekly')
        if got.get('ok'):
            filed[key] = {'url': got['url'], 'at': now}
        out.append({**p, 'url': got.get('url')})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(filed, indent=1))
    return out


def _pct(x) -> str:
    return '' if x is None else f'{x:.0%}'


def spend_section(sp: Optional[dict], before: Optional[dict] = None) -> str:
    """Where the week's tokens went, from every session on every machine (dispatcher/spend.py), with the flags."""
    if not sp or not sp.get('total'):
        return ''
    e = html.escape
    money = lambda v: f'${v:,.2f}'      # noqa: E731
    trend = ''
    if before and before.get('per_merged_pr'):
        change = sp['per_merged_pr'] / before['per_merged_pr'] - 1
        trend = f' ({change:+.0%} on the week before, {money(before["per_merged_pr"])})'
    lines = [f'<p>{money(sp["total"])} in all. {money(sp["reached_merge"])} on the {sp["merged_prs"]} tasks that merged '
             f'({money(sp["per_merged_pr"])} each{trend}), {money(sp["tasks_not_merged"])} on tasks not merged yet, '
             f'{money(sp["no_task"])} on no task (chats with you, GOD and other bots).</p>']
    def table(title, d, n=8):
        rows = ''.join(f'<tr><th>{e(str(k))}</th><td>{money(v)}</td></tr>' for k, v in list(d.items())[:n])
        return f'<div><h3>{e(title)}</h3><table>{rows}</table></div>' if rows else ''
    lines.append('<div class="scroll spend">' + table('By model', sp['by_model']) + table('By role', sp['by_role'])
                 + table('By machine', sp['by_machine']) + table('By repo', sp['by_repo']) + '</div>')
    link = lambda t: f'<a href="https://github.com/{e(t.split("#")[0])}/issues/{e(t.split("#")[1])}">{e(t)}</a>'      # noqa: E731
    tops = ''.join(f'<tr><th>{link(t["task"])}</th><td>{money(t["usd"])}</td><td>{t["sessions"]}</td><td>{"merged" if t["merged"] else ""}</td></tr>'
                   for t in sp['top_tasks'][:10])
    if tops:
        lines.append(f'<h3>Costliest tasks</h3><div class="scroll"><table><tr><th>Task</th><th>Spend</th><th>Sessions</th><th></th></tr>{tops}</table></div>')
    woke = ''.join(f'<tr><th>{link(w["task"])}</th><td>{e(w["role"])}</td><td>{e(w["machine"])}</td><td>{w["wakes"]}</td><td>{money(w["usd"])}</td></tr>'
                   for w in sp['many_wakes'][:10])
    if woke:
        lines.append(f'<h3>Workers woken many times</h3><div class="scroll"><table><tr><th>Task</th><th>Role</th><th>Machine</th>'
                     f'<th>Wakes</th><th>Spend</th></tr>{woke}</table></div>')
    late = ''.join(f'<tr><th>{link(t)}</th><td>{money(v)}</td></tr>' for t, v in list(sp['after_close'].items())[:10])
    if late:
        lines.append(f'<h3>Spend after the task closed</h3><div class="scroll"><table><tr><th>Task</th><th>Spend</th></tr>{late}</table></div>')
    return '<h2>Where the tokens went</h2>' + ''.join(lines)


def _words(label: str) -> str:
    return label.replace('-', ' ')


def judge_parts(summary: dict, sample: int = 0) -> tuple:
    """#679 (owner, 6 Dec 2026): the judge's outliers as cards under the three biggest problems, outside their ranking and never filed
    (a retro already runs on each), and its labels per repo as counts in "What the judge said". Both empty with no judged task."""
    e = html.escape
    judged = {repo: s for repo, s in (summary or {}).items() if s.get('judged')}
    cards = []
    for s in judged.values():
        for o in s.get('outliers') or []:
            labels, why = o.get('labels') or {}, o.get('why') or {}
            worst = [name for name, allowed in judgemod.LABELS.items() if labels.get(name) == allowed[-1]]
            repo, _, number = o['task'].partition('#')
            reasons = ''.join(f'<p>{e(_words(name))} {e(labels[name])}: {e(why.get(name) or "")}</p>' for name in worst)
            cards.append(f'<div class="grill-card problem"><div class="rank">!</div><div><h3><a href="https://github.com/{e(repo)}/issues/'
                         f'{e(number)}">{e(o["task"])}</a> judged {e(" and ".join(labels[n] for n in worst))}</h3>{reasons}'
                         '<p class="small">A retro runs on this task; it is not filed again here.</p></div></div>')
    outliers = (f'<h3 style="margin-top:18px">The judge\'s outliers</h3><div class="problems">{"".join(cards)}</div>') if cards else ''
    rows = ''.join(f'<tr><th>{e(repo)}</th><td>{s["judged"]}</td>' + ''.join(
        '<td>' + ', '.join(f'{(s.get(name) or {}).get(v, 0)} {e(_words(v))}' for v in allowed) + '</td>' for name, allowed in judgemod.LABELS.items())
        + '</tr>' for repo, s in judged.items())
    about = f'About one merge in {sample} gets the judge; i' if sample else 'I'
    table = (f'<h2>What the judge said</h2><p class="meta">{about}t reads the session, the spec and the diff of a merged task.</p>'
             '<div class="scroll"><table><tr><th>Repo</th><th>Judged</th><th>Efficiency</th><th>Spec fit</th></tr>'
             f'{rows}</table></div>') if rows else ''
    return outliers, table


def render(data: dict, problems: list) -> str:
    e = html.escape
    week = time.strftime('%d %b', time.gmtime(data['since'])) + ' to ' + time.strftime('%d %b %Y', time.gmtime(data['until']))
    css = (ROOT / 'review' / 'grill.css').read_text()
    order = ('grill', 'prototype', 'prototype-gate', 'build', 'verify', 'merge-gate')
    cards = []
    for i, p in enumerate(problems, 1):
        what = (f'${p["value"]:.2f} of ${p["total"]:.2f}' if p['part'] == 'spend' else f'{hours(p["value"])} of {hours(p["total"])}')
        link = f'<a href="{e(p["url"])}">{e(p["url"].rsplit("/", 1)[-1] if p.get("url") else "")}</a>' if p.get('url') else ''
        filed = ('Filed earlier, still open for its design session: ' if p.get('filed_before') else 'Filed for a design session: ') + link if link else ''
        tasks = ', '.join(f'<a href="https://github.com/{e(t.split("#")[0])}/issues/{e(t.split("#")[1])}">{e(t)}</a>' for t, _v in p['tasks'][:6])
        cards.append(f'<div class="grill-card problem"><div class="rank">{i}</div><div><h3>{e(p["step"])} in {e(p["repo"])}: '
                     f'{e(PART_WORDS[p["part"]])}, {p["share"]:.0%} of the week\'s {"spend" if p["part"] == "spend" else "time"}</h3>'
                     f'<p>{e(what)}. Tasks: {tasks}</p><p class="small">{filed}</p></div></div>')
    rows = []
    has_cost = any(r['cost'] for r in data['table'].values())       # columns with no figure yet are left out, never shown empty
    has_out = any(any((r.get('outcomes') or {}).values()) for r in data['table'].values())
    for repo, r in data['table'].items():
        c = r['cost']
        sized = ' / '.join(f'{k} ${c[k]:.2f}' for k in ('small', 'big') if k in c)
        ftr = r['first_time_right']
        o = r.get('outcomes') or {}
        cost = f'${c["median"]:.2f}' + (f' ({e(sized)})' if sized else '') if c else ''
        outcomes = f'{o.get("good", 0)} good, {o.get("bad", 0)} bad, {o.get("pending", 0)} waiting' if any(o.values()) else ''
        ci = f' / {_pct(ftr["ci"])}' if 'ci' in ftr else ''
        rows.append(f'<tr><th>{e(repo)}</th><td>{r["merged"]}</td><td>{_pct(r["autonomy"])}</td>'
                    f'<td>{hours(r["cycle"]["median"])} / {hours(r["cycle"]["p90"])}</td>' + (f'<td>{cost}</td>' if has_cost else '') +
                    f'<td>{_pct(r["flow_efficiency"])} / {_pct(r["flow_efficiency_no_owner"])}</td>'
                    f'<td>{_pct(ftr.get("spec"))} / {_pct(ftr.get("merge"))}{ci}</td>' + (f'<td>{outcomes}</td>' if has_out else '') + '</tr>')
    steps_rows = []
    for repo, r in data['table'].items():
        cells = ''.join(f'<td>{hours(r["steps"][s]["median"])} / {hours(r["steps"][s]["p90"])}</td>' if s in r['steps'] else '<td></td>' for s in order)
        steps_rows.append(f'<tr><th>{e(repo)}</th>{cells}</tr>')
    flow = ''.join(f'<li><b>{e(s)}</b></li>' for s in order)
    m_rows = ''.join(f'<tr><th>{e(m)}</th><td>{v["tasks"]}</td><td>{hours(v["agent"])}</td><td>{hours(v["machine"])}</td></tr>'
                     for m, v in sorted(data['machines'].items()))
    rt = data['routing']
    replay = data.get('replay') or {}
    cases = sum(v.get('cases', 0) for v in (replay.get('result') or {}).values())
    right = sum(v.get('right', 0) for v in (replay.get('result') or {}).values())
    routed = rt.get('routed_to_open_session', 0) + rt.get('new_session', 0)
    routing = '' if not routed and not cases else (f'<h2>Routing</h2><p>GOD sent {rt.get("routed_to_open_session", 0)} ideas to an open design session and started {rt.get("new_session", 0)} new; '
               f'you redirected {rt.get("redirected_by_owner", 0)}.' + (f' The replay judge agrees with {right} of {cases} past decisions.' if cases else '') + '</p>')
    failed = ''.join(f'<tr><td>{e(k)}</td><td>{v}</td></tr>' for k, v in data['failed'].items())
    spent = spend_section(data.get('spend'), data.get('spend_before'))
    outliers, judged = judge_parts(data.get('judge'), data.get('judge_sample') or 0)
    per_repo = ('<h2>Per repo</h2><div class="scroll"><table><tr><th>Repo</th><th>Merged</th><th>Autonomy</th><th>Cycle median / p90</th>'
                + ('<th>Cost per PR (median)</th>' if has_cost else '') +
                '<th>Flow efficiency / without your wait</th><th>First-time-right spec / merge / CI</th>'
                + ('<th>Outcomes after 1 and 7 days</th>' if has_out else '') + f'</tr>{"".join(rows)}</table></div>') if rows else ''
    step_times = (f'<h2>Time in each step, median / p90</h2><ol class="flow">{flow}</ol><div class="scroll"><table><tr><th>Repo</th>'
                  + ''.join(f'<th>{e(s)}</th>' for s in order) + f'</tr>{"".join(steps_rows)}</table></div>') if rows else ''
    tables = per_repo + judged + step_times
    return f'''<!doctype html>
<html lang="en" class="grill-base"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Factory week {e(week)}</title>
<style>{css}
main {{ max-width: 1100px; margin: 0 auto; padding: 24px 20px 60px; }}
.top {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; }}
.problems {{ display: grid; gap: 10px; }}
.problem {{ display: grid; grid-template-columns: 36px 1fr; gap: 10px; }}
.problem .rank {{ font-family: var(--serif); font-size: 26px; color: var(--accent); }}
.scroll {{ overflow-x: auto; }}
.spend {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 12px; }}
.flow {{ display: flex; flex-wrap: wrap; gap: 6px; list-style: none; padding: 0; margin: 0 0 10px; }}
.flow li {{ border: 1px solid var(--rule); border-radius: 999px; padding: 2px 10px; background: var(--panel); font-size: 13px; }}
.flow li + li::before {{ content: "\\2192"; margin-right: 6px; color: var(--ink-3); }}
</style></head>
<body><main>
<div class="top"><h1>Factory week, {e(week)}</h1><button class="grill-btn" id="orca" type="button">Open in Orca</button></div>
<p class="meta">Read from the issues, the dispatcher's log and each session's spend line. Each problem below is filed as a design task with its numbers.</p>
<h2>The three biggest problems</h2><div class="problems">{"".join(cards)}</div>
{outliers}
{tables}
{f'<h2>Machines</h2><div class="scroll"><table><tr><th>Machine</th><th>Tasks</th><th>Agent working</th><th>Waiting on the machine</th></tr>{m_rows}</table></div>' if m_rows else ''}
{spent}
{routing}
{f'<h2>Failed runs by cause</h2><div class="scroll"><table><tr><th>Cause</th><th>Runs</th></tr>{failed}</table></div>' if failed else ''}
</main>
<script>
document.getElementById('orca').addEventListener('click', async (ev) => {{
  const b = ev.currentTarget; b.disabled = true;
  try {{ const r = await fetch('weekly/open-in-orca', {{method: 'POST'}}); b.textContent = r.ok ? 'Opened in Orca' : 'Orca did not open it'; }}
  catch (_) {{ b.textContent = 'Orca did not open it'; }}
  finally {{ b.disabled = false; }}
}});
</script>
</body></html>'''


def write(state, data: dict, problems: list) -> Path:
    out = folder(state)
    out.mkdir(parents=True, exist_ok=True)
    page = render(data, problems)
    dated = out / f'{time.strftime("%Y-%m-%d", time.gmtime(data["until"]))}.html'
    dated.write_text(page)
    (out / 'index.html').write_text(page)
    return dated


def run(config, state, argv: list, now: Optional[float] = None, force: bool = False, file_change: Optional[Callable] = None,
        opener: Optional[Callable] = None, gh=None, small_max: int = 150) -> Optional[Path]:
    """Housekeeping, once a week (or `dispatch weekly`): gather, file the three problems, write and open the page. Returns its path."""
    from . import askpage, focus, sessions
    now = now or time.time()
    if not force and not due(state, now):
        return None
    data = gather(config, state, now, gh, small_max)
    history = folder(state) / 'spend.json'
    try:
        data['spend_before'] = json.loads(history.read_text())
    except (OSError, ValueError):
        data['spend_before'] = None
    week = time.strftime('%Y-%m-%d', time.gmtime(now))
    problems = file_problems(state, data['problems'], config.home_repo, week, now, file_change or sessions.file_change)
    path = write(state, data, problems)
    (folder(state) / 'stamp').write_text(str(now))
    if data.get('spend'):
        history.write_text(json.dumps({k: data['spend'][k] for k in ('total', 'per_merged_pr', 'merged_prs')}))
    try:
        (opener or focus.open_in_chrome)(askpage.ensure_server(state, argv) + 'weekly')
    except (RuntimeError, OSError) as err:
        print(f'dispatch: weekly page did not open: {err}', flush=True)
    return path
