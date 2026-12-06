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
FIELDS = 'number,title,labels,comments,createdAt,closedAt'
PART_WORDS = {'agent': 'agent working', 'owner': 'waiting on the owner', 'machine': 'waiting on a machine', 'spend': 'spend'}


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


def issues(repo: str, since: float, gh=None) -> list:
    """The dispatcher's tasks in `repo` touched since `since`, open or closed, with each comment's time."""
    gh = gh or _gh()
    day = time.strftime('%Y-%m-%d', time.gmtime(since))
    got = json.loads(gh('issue', 'list', '-R', repo, '--state', 'all', '--limit', '300', '--search', f'updated:>={day}', '--json', FIELDS) or '[]')
    return [dict(i, repo=repo) for i in got if any(l['name'].startswith('step:') for l in i.get('labels') or [])]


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


def first_push_green(repo: str, pr: str, gh=None) -> Optional[bool]:
    """Whether CI passed on the PR's first pushed commit that has checks; None when no commit has any."""
    gh = gh or _gh()
    try:
        commits = json.loads(gh('pr', 'view', str(pr), '-R', repo, '--json', 'commits') or '{}').get('commits') or []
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


def gather(config, state, now: float, gh=None, small_max: int = 150, window: float = WEEK) -> dict:
    """Everything the page shows, for the window (a week) ending `now`."""
    from . import outcome, route
    since = now - window
    gates = {s.name: s.gate for s in config.steps if s.kind == 'owner-gate'}
    rows = wakeups(state)
    facts = []
    for repo in config.repos:
        try:
            found = issues(repo, since, gh)
        except Exception as err:        # noqa: BLE001 - one unreadable repo leaves its row out, never the page
            print(f'dispatch: weekly: {repo}: {str(err)[:200]}', file=sys.stderr, flush=True)   # stdout is `dispatch metrics`' JSON
            continue
        for issue in found:
            f = metrics.task_facts(issue, gates, [r for r in rows if r.get('task') == f'{repo}#{issue["number"]}'], now=now)
            if f.get('merged') is not None and since <= f['merged'] < now and f.get('pr'):
                f['size'] = pr_size(repo, f['pr'], small_max, gh)
                f['ci_first'] = first_push_green(repo, f['pr'], gh)
            facts.append(f)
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
    return {'since': since, 'until': now, 'table': table, 'problems': metrics.biggest(week_facts), 'machines': machines,
            'routing': routing, 'replay': replay, 'failed': failed_runs(config.home_repo, since, gh), 'facts': week_facts,
            'judge': judgemod.summary(Path(state), window, now), 'judge_sample': getattr(config, 'judge_sample', 0)}     # #679: the sampled judge's labels per repo and its outliers


def _trim(span: dict, since: float, until: float) -> dict:
    """The part of a step visit inside the week; the split keeps its proportions."""
    s, e = max(span['start'], since), min(span['end'], until)
    whole = span['end'] - span['start']
    k = (e - s) / whole if whole else 0
    return {**span, 'start': s, 'end': e, **{p: span[p] * k for p in metrics.PARTS}}


def hours(seconds: float) -> str:
    return f'{seconds / 3600:.1f} h' if seconds >= 3600 else f'{seconds / 60:.0f} min'


def problem_text(p: dict, week: str) -> str:
    """The issue that carries a problem to a design session: its numbers are the facts."""
    what = (f'${p["value"]:.2f}, {p["share"]:.0%} of the week\'s ${p["total"]:.2f}' if p['part'] == 'spend'
            else f'{hours(p["value"])} {PART_WORDS[p["part"]]}, {p["share"]:.0%} of the week\'s {hours(p["total"])}')
    title = f'Weekly metrics: {p["step"]} in {p["repo"]} took {p["share"]:.0%} of the week\'s {"spend" if p["part"] == "spend" else "time"}'
    tasks = ''.join(f'\n- {t}' for t in p['tasks'][:10])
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
        tasks = ', '.join(f'<a href="https://github.com/{e(t.split("#")[0])}/issues/{e(t.split("#")[1])}">{e(t)}</a>' for t in p['tasks'][:6])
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
    week = time.strftime('%Y-%m-%d', time.gmtime(now))
    problems = file_problems(state, data['problems'], config.home_repo, week, now, file_change or sessions.file_change)
    path = write(state, data, problems)
    (folder(state) / 'stamp').write_text(str(now))
    try:
        (opener or focus.open_in_chrome)(askpage.ensure_server(state, argv) + 'weekly')
    except (RuntimeError, OSError) as err:
        print(f'dispatch: weekly page did not open: {err}', flush=True)
    return path
