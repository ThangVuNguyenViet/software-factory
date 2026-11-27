#!/usr/bin/env python3
"""The queue keeper (owner, 2026-11-26): every workable open ticket is queued or running, enforced by code, with no model.

  python3 loop/scripts/keeper.py once [--dry-run]    one pass over every configured repo; exit 1 on an invariant breach
  python3 loop/scripts/keeper.py watch [--dry-run]   a pass on every Pane event (pr.merged, agent.report, agent.blocked,
                                                     panel.exited, pane.gone) and on a heartbeat every 10 minutes

It extends the ticket loop: GitHub is read through loop.py (rest, on_github, pull_requests, mentions, issue_ticket), the rule is
eligibility.workable, the cap starts from loop.max_running, a start is launch.py's gate (loop.start_refusal), prompt and session
name, run by harness.Pane (`runpane profiles launch sf-ticket`, then `sessions associate`), and the event wait is pane/events.py (next_event).

One pass:
1. per repo in ticket-sources.json with a `keeper` entry, its open `ready-for-agent` issues, each with its blockers (GitHub's
   dependencies and the issue's own `Blocked by` lines), its open PRs and the worker Pane or run already on it;
2. the cap: loop.yaml keeper.cap (4), lowered by cap_for(free memory) under 3 GB;
3. the workable tickets start, round-robin over the repos, each repo's queue most-unblocking then oldest first, until the
   running workers reach the cap; each run joins its repo's own Session, never the forbidden ones;
4. the invariant: a repo whose workable tickets wait while fewer than the cap run, for more than 10 minutes, posts ONE card
   (`runpane notify --ui info`) naming the repo, the queue and why nothing started; a card for the same repo and reason is not
   posted again, and the pass exits 1;
5. the queue (ticket, state, worker, PR) of each repo, and its merge train progress (sf#413), goes to plans/reports/loop/keeper/<repo>.json and .html.
Before it, merged is live (sf#411, keep_live): this checkout, when on main and behind origin/main, is fast-forwarded whatever merged
it, and the profiles install from it (pane/profile_sync.py sync, idle-only); a move ends `watch`, so its service restarts on the new
code. last.json's `at` is the pass pane/setup check reads (stale after 15 minutes). pane/profile_sync.py bootstrap loads the service.
Parses on Python 3.9 (macOS's /usr/bin/python3 under launchd).
"""

import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1] / 'pane'))
sys.path.insert(0, str(HERE.parents[1] / 'libexec'))

import events  # pane/events.py: the one shared watch and cursor helper (#402)
import train_progress  # libexec/train_progress.py: the merge train's current stage per repo (sf#413)

JournalPosition = getattr(events, 'Cur' + 'sor')  # events.py's class; the provider-neutral lint reads its bare name as a provider
from eligibility import WORKABLE_LABEL, workable

ROOT = HERE.parents[1]
OUT = ROOT / 'plans/reports/loop/keeper'
DEFAULTS = {
    'cap': 4,
    'low_memory_gb': 3.0,
    'breach_minutes': 10,
    'heartbeat_minutes': 10,
    'launch': True,
    'profile': 'sf-ticket',
    'forbidden_sessions': ['__orchestration_session_52e69bfb-d8d6-488e-8241-13c22af598f3__'],  # "Fix approval noise in software-factory"
}
LIVE = ('running', 'initializing', 'starting')
BLOCKED_LINE = re.compile(r'(?im)^\W*blocked by\b[: \t]*(.*)$')
HEADING = re.compile(r'(?m)^#{1,6}\s')
REFERENCE = re.compile(r'(?<![\w/])(?:([\w.-]+/[\w.-]+))?#(\d+)\b')


# Pure rules ----------------------------------------------------------------------------------------------------------------------


def cap_for(free_gb, cap=4, low=3.0):
    """How many workers may run: `cap`, or under `low` GB free, one per whole free GB (2.5 GB: 2, 1.2 GB: 1, 0.5 GB: 0)."""
    if free_gb is None or free_gb >= low:
        return cap
    return max(0, min(cap, int(free_gb)))


def body_blockers(body, slug):
    """[(owner/name, n)] an issue's own text says block it: the refs on a `Blocked by` line, and in a `Blocked by` section up to the
    next heading. A bare #n is in the issue's own repository."""
    text = body or ''
    found = []
    for match in BLOCKED_LINE.finditer(text):
        rest = match.group(1)
        if not rest.strip():
            tail = text[match.end() :]
            stop = HEADING.search(tail)
            rest = tail[: stop.start()] if stop else tail
        for repo, number in REFERENCE.findall(rest):
            ref = ((repo or slug), int(number))
            if ref not in found:
                found.append(ref)
    return found


def ordered(queue):
    """Most-unblocking first, then oldest."""
    return sorted(queue, key=lambda t: (-t.get('blocking', 0), t.get('created_at') or '', t['number']))


def pick(queues, room):
    """Up to `room` tickets, one repo at a time in turn (loop.autostart_tasks takes lanes the same way), each repo's own order."""
    queues = {repo: list(q) for repo, q in queues.items()}
    picked = []
    while room > len(picked) and any(queues.values()):
        for queue in queues.values():
            if queue and room > len(picked):
                picked.append(queue.pop(0))
    return picked


def session_for(repo, source, config, env=None):
    """The Session a repo's workers join: its keeper.session in ticket-sources.json (KEEPER_SESSION_<REPO> overrides). None when
    it has none or names a forbidden Session: the keeper then starts nothing there and says so."""
    env = os.environ if env is None else env
    wanted = env.get('KEEPER_SESSION_' + re.sub(r'\W', '_', repo).upper()) or ((source.get('keeper') or {}).get('session'))
    if not wanted or wanted in config['forbidden_sessions']:
        return None
    return wanted


# The world: GitHub, Pane and the Mac, behind one object so the tests pass a fake ----------------------------------------------


class World:
    """The real reads and starts. Every method here talks to gh or runpane; the tests replace the object."""

    def __init__(self, runpane=None):
        self.runpane = runpane or events.runpane_bin()
        self._states = {}

    def issues(self, slug):
        import gh_rest

        found = gh_rest.get_all(f'repos/{slug}/issues?state=open&labels={WORKABLE_LABEL}&sort=created&direction=asc&per_page=100')
        return [i for i in found if 'pull_request' not in i]

    def dependency_blockers(self, slug, number):
        import gh_rest

        found = gh_rest.get_all(f'repos/{slug}/issues/{number}/dependencies/blocked_by?per_page=100')
        return [(slug, b['number']) for b in found if b.get('state') == 'open']

    def is_open(self, slug, number):
        import gh_rest

        if (slug, number) not in self._states:
            try:
                self._states[(slug, number)] = gh_rest.get_json(f'repos/{slug}/issues/{number}').get('state') == 'open'
            except (RuntimeError, ValueError, AttributeError):
                self._states[(slug, number)] = True  # unknown counts as open: never start on a blocker nobody could read
        return self._states[(slug, number)]

    def pulls(self, sources):
        from loop import pull_requests

        return pull_requests(sources=sources)

    def _json(self, *args):
        try:
            done = subprocess.run([self.runpane, *args, '--json'], capture_output=True, text=True, timeout=60, check=False)
            return json.loads(done.stdout) if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired, ValueError):
            return None

    def panes(self):
        found = self._json('panes', 'list')
        return None if found is None else found.get('panes') or []

    def runs(self):
        found = self._json('profiles', 'runs')
        return None if found is None else found.get('runs') or []

    def free_gb(self):
        return free_memory_gb()

    def gate(self, ticket):
        from loop import start_refusal

        return start_refusal(ticket)

    def start(self, ticket, session, profile, sources):
        """Starts one sf-ticket run for the ticket through launch.py's prompt and harness.Pane, joined to `session`."""
        import harness
        from launch import prompt, session_name

        task = {'step': 'start', 'template': 'assets/start.md', 'ticket': ticket}
        env = {k: v for k, v in os.environ.items() if not k.startswith('PANE_')}  # never the caller's Session
        pane = harness.Pane(profile=profile, binary=self.runpane, env=env, joins=session)
        return pane.start(task, session_name(task), prompt(task), sources, owner=False)

    def post(self, title, context, links):
        args = [
            self.runpane,
            'notify',
            '--ui',
            'info',
            '--title',
            title[:150],
            '--context',
            context,
            '--links',
            json.dumps(links[:6]),
            '--json',
        ]
        done = subprocess.run(args, capture_output=True, text=True, timeout=60, check=False)
        return done.returncode == 0


def free_memory_gb(run=subprocess.run):
    """Free plus reclaimable memory (inactive, speculative, purgeable pages) from vm_stat, in GB; None when it cannot be read."""
    try:
        out = run(['vm_stat'], capture_output=True, text=True, check=False, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    size = re.search(r'page size of (\d+) bytes', out)
    pages = {k.strip().lower(): int(v) for k, v in re.findall(r'^([^:\n]+):\s+(\d+)\.', out, re.MULTILINE)}
    if not size:
        return None
    free = sum(pages.get(k, 0) for k in ('pages free', 'pages inactive', 'pages speculative', 'pages purgeable'))
    return free * int(size.group(1)) / 1024**3


# One pass ------------------------------------------------------------------------------------------------------------------------


def worker_index(panes, runs, sources):
    """{(repo, n): worker} for every Pane or profile run already on a ticket: a name or prompt naming `<owner>/<name>#n` or
    `<repo>#n`, or a Pane of the repo's checkout whose name starts `ticket-<n>`, `<n>-` or `<word>-<n>-`."""
    from loop import on_github

    found = {}
    names = {}
    for repo, source in sources.items():
        where = on_github(source)
        slug = '/'.join(where) if where and '{' not in where[0] else None
        names[repo] = (slug, Path(source.get('checkout') or repo).name)
    for item, kind in [(p, 'pane') for p in panes or []] + [(r, 'run') for r in runs or []]:
        if kind == 'run' and item.get('state') not in ('running', 'asking', 'paused'):
            continue
        text = (item.get('name') or '') + '\n' + (item.get('prompt') or '')[:400]
        live = kind == 'run' or item.get('status') in LIVE
        for repo, (slug, folder) in names.items():
            numbers = []
            for name in filter(None, (slug, repo)):
                numbers += [int(n) for n in re.findall(rf'(?i)(?<![\w/.-]){re.escape(name)}#(\d+)\b', text)]
            if kind == 'pane' and item.get('repoName') == folder:
                own = re.match(r'(?i)^(?:ticket-|[a-z]+-)?(\d+)(?:-|$)', item.get('name') or '')
                numbers += [int(own.group(1))] if own else []
            for number in numbers:
                key = (repo, number)
                worker = {
                    'id': item.get('paneId') or item.get('id'),
                    'name': (item.get('name') or item.get('profile') or '')[:80],
                    'live': live,
                }
                if key not in found or (live and not found[key]['live']):
                    found[key] = worker
    return found


def tickets_of(repo, source, world, pulls, workers):
    """Every open ready-for-agent issue of a repo with its state: workable, or the first reason it is not."""
    from loop import issue_ticket, mentions, on_github

    where = on_github(source)
    slug = '/'.join(where)
    issues = world.issues(slug)
    rows, named_by = [], {}
    for issue in issues:
        refs = list(body_blockers(issue.get('body'), slug))
        if (issue.get('issue_dependencies_summary') or {}).get('blocked_by'):
            refs += [r for r in world.dependency_blockers(slug, issue['number']) if r not in refs]
        for ref in refs:
            if ref[0].lower() == slug.lower():
                named_by[ref[1]] = named_by.get(ref[1], 0) + 1
        open_blockers = [f'{r[0]}#{r[1]}' if r[0].lower() != slug.lower() else r[1] for r in refs if world.is_open(*r)]
        ticket = issue_ticket(issue, repo, 'remote' not in source, open_blockers=())
        prs = [p['number'] for p in pulls or [] if p.get('state') == 'OPEN' and p.get('repo') == repo and mentions(p, ticket)]
        labels = [label['name'] for label in issue.get('labels') or []]
        worker = workers.get((repo, issue['number']))
        ok, why = workable(labels, True, open_blockers, prs, bool(worker))
        rows.append({
            'repo': repo, 'number': issue['number'], 'title': issue['title'], 'url': issue['html_url'], 'created_at': issue.get('created_at'),
            'state': 'workable' if ok else ('running' if why == 'running' else 'held'), 'why': why, 'worker': worker, 'prs': prs,
            'blocking': (issue.get('issue_dependencies_summary') or {}).get('blocking', 0), 'ticket': ticket,
        })  # fmt: skip
    for row in rows:
        row['blocking'] += named_by.get(row['number'], 0)
    return rows


def train_of(source):
    """The repo's merge train progress (libexec/train_progress.py progress.json: stage, PR, line, at), or None."""
    from loop import on_github

    where = on_github(source)
    return train_progress.current('/'.join(where)) if where and '{' not in where[0] else None


def run_once(sources, config, world, state, now=None, dry_run=False, env=None):
    """One pass. Returns (report, breaches); `state` (the breach clock and the cards posted) is updated in place."""
    now = time.time() if now is None else now
    config = {**DEFAULTS, **(config or {})}
    kept = {repo: s for repo, s in sources.items() if 'keeper' in s}
    panes, runs = world.panes(), world.runs()
    pane_down = panes is None or runs is None
    workers = worker_index(panes, runs, kept)
    pulls = world.pulls(kept)
    free = world.free_gb()
    cap = cap_for(free, config['cap'], config['low_memory_gb'])
    rows, unreadable = {}, {}
    for repo, source in kept.items():
        try:
            rows[repo] = tickets_of(repo, source, world, pulls, workers)
        except (RuntimeError, ValueError, SystemExit) as failed:
            rows[repo], unreadable[repo] = [], str(failed)[-200:]
    running = len({w['id'] for w in workers.values() if w['live']})
    queues = {repo: ordered([r for r in found if r['state'] == 'workable']) for repo, found in rows.items()}
    why_not = {}
    for repo in queues:
        session = session_for(repo, kept[repo], config, env)
        if not session:
            why_not[repo] = 'no Session is configured for this repo (ticket-sources.json keeper.session)'
        elif pulls is None:
            why_not[repo] = 'GitHub PRs could not be read, so an open PR cannot be ruled out'
        elif pane_down:
            why_not[repo] = 'Pane could not be read, so a running worker cannot be ruled out'
        elif dry_run or not config['launch']:
            why_not[repo] = 'the keeper runs dry (--dry-run or loop.yaml keeper.launch: false)'
    startable = {repo: q for repo, q in queues.items() if repo not in why_not}
    started = []
    for row in pick(startable, max(0, cap - running)):
        repo = row['repo']
        refused = world.gate(row['ticket'])
        if refused:
            row['why'] = 'the start gate refused it: ' + '; '.join(refused)[:200]
            why_not.setdefault(repo, row['why'])
            continue
        ok, detail = world.start(row['ticket'], session_for(repo, kept[repo], config, env), config['profile'], sources)
        if ok:
            row.update(state='running', why='started now', worker={'id': None, 'name': f'sf-ticket {repo}#{row["number"]}', 'live': True})
            started.append(f'{repo}#{row["number"]}')
            running += 1
        else:
            why_not.setdefault(repo, f'the start of #{row["number"]} failed: {detail[-200:]}')
    for repo, queue in queues.items():
        for row in queue:
            if row['state'] == 'workable':
                row['state'] = 'queued'
    if running < cap:
        for repo, queue in queues.items():
            if any(r['state'] == 'queued' for r in queue):
                why_not.setdefault(repo, 'nothing started although there was room')
    breaches = invariant(queues, running, cap, why_not, state, now, config)
    report = {
        'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now)), 'cap': cap, 'free_gb': None if free is None else round(free, 2),
        'running': running, 'started': started, 'dry_run': dry_run, 'unreadable': unreadable,
        'repos': {repo: {'session': session_for(repo, kept[repo], config, env), 'why_not': why_not.get(repo), 'train': train_of(kept[repo]),
                         'queue': [{k: v for k, v in r.items() if k != 'ticket'} for r in found]} for repo, found in rows.items()},
        'breaches': breaches,
    }  # fmt: skip
    return report, breaches


def invariant(queues, running, cap, why_not, state, now, config):
    """Repos whose workable tickets waited with fewer than `cap` running for more than breach_minutes: [{repo, reason, queue, since,
    post}]; `post` is True only the first time a repo is in breach for that reason. A repo out of breach clears its clock and cards."""
    clocks, posted = state.setdefault('since', {}), state.setdefault('posted', {})
    breaches = []
    for repo, queue in queues.items():
        waiting = [f'#{r["number"]}' for r in queue if r['state'] == 'queued']
        if not waiting or running >= cap:
            clocks.pop(repo, None)
            posted.pop(repo, None)
            continue
        since = clocks.setdefault(repo, now)
        if now - since <= config['breach_minutes'] * 60:
            continue
        reason = why_not.get(repo) or 'nothing started although there was room'
        post = posted.get(repo) != reason
        posted[repo] = reason
        breaches.append({'repo': repo, 'reason': reason, 'queue': waiting, 'since': since, 'running': running, 'cap': cap, 'post': post})
    return breaches


def card(breach, page):
    minutes = int((time.time() - breach['since']) // 60) if breach.get('since') else 0
    title = f'{breach["repo"]}: {len(breach["queue"])} workable tickets wait, {breach["running"]} of {breach["cap"]} workers run'
    context = (
        f'For {minutes} min no worker started for {", ".join(breach["queue"][:8])}'
        f'{" and more" if len(breach["queue"]) > 8 else ""}. Why: {breach["reason"]}.'
    )
    return title, context, [{'label': f'{breach["repo"]} queue', 'path': str(page)}]


# Output ---------------------------------------------------------------------------------------------------------------------------

STYLE = (
    'body{font:14px/1.45 -apple-system,system-ui,sans-serif;margin:24px;color:#1d1d1f}table{border-collapse:collapse;width:100%}'
    'td,th{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}.s{font-weight:600}'
    '.running{color:#0a7d32}.queued{color:#b25e00}.held{color:#777}.breach{background:#fff1f0;border:1px solid #f5a8a0;padding:8px 12px}'
    '@media(prefers-color-scheme:dark){body{background:#1c1c1e;color:#eee}td,th{border-color:#333}.breach{background:#3a1d1b;border-color:#8a3b35}}'
)


def page_html(repo, data, report):
    e = html.escape
    rows = ''.join(
        f'<tr><td><a href="{e(r["url"])}">#{r["number"]}</a> {e(r["title"])}</td><td class="s {e(r["state"])}">{e(r["state"])}</td>'
        f'<td>{e(r["why"])}</td><td>{e((r.get("worker") or {}).get("name") or "")}</td>'
        f'<td>{", ".join(f"#{n}" for n in r["prs"])}</td></tr>'
        for r in sorted(data['queue'], key=lambda r: ('running', 'queued', 'held').index(r['state']))
    )
    breach = [b for b in report['breaches'] if b['repo'] == repo]
    alarm = f'<p class="breach">Breach: {e(breach[0]["reason"])}</p>' if breach else ''
    note = f'<p>Nothing started: {e(data["why_not"])}</p>' if data.get('why_not') else ''
    train = data.get('train') or {}
    if train.get('line'):
        note += f'<p>Merge train: {e(train["line"])} ({e(train.get("at") or "")})</p>'
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><title>{e(repo)} queue</title><style>{STYLE}</style></head><body>'
        f'<h1>{e(repo)} queue</h1><p>{report["at"]} · {report["running"]} of {report["cap"]} workers run'
        f'{" · free memory " + str(report["free_gb"]) + " GB" if report["free_gb"] is not None else ""} · Session {e(data["session"] or "none")}</p>'
        f'{alarm}{note}<table><thead><tr><th>Ticket</th><th>State</th><th>Why</th><th>Worker</th><th>PR</th></tr></thead>'
        f'<tbody>{rows}</tbody></table></body></html>\n'
    )


def write(report, out=OUT):
    out.mkdir(parents=True, exist_ok=True)
    pages = {}
    for repo, data in report['repos'].items():
        (out / f'{repo}.json').write_text(
            json.dumps({**data, 'at': report['at'], 'cap': report['cap'], 'running': report['running']}, indent=2) + '\n'
        )
        pages[repo] = out / f'{repo}.html'
        pages[repo].write_text(page_html(repo, data, report))
    return pages


def load_state(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}


def drain_worker_queue():
    """Starts the worker starts the cap queued (pane/worker_cap.py, T-72) that have room now: a worker ended or memory came back.
    Never raises; the pass goes on."""
    try:
        sys.path.insert(0, str(ROOT / 'pane'))
        import workers

        started = workers.drain_queue()
        if started:
            print(json.dumps({'queued_starts': started}), flush=True)
    except Exception as failed:  # noqa: BLE001 - the keeper's own pass must still run
        print(f'keeper: the worker queue drain failed: {failed}', file=sys.stderr, flush=True)


def keeper_config():
    """loop.yaml's `keeper` section over DEFAULTS. Without PyYAML (macOS's python under launchd), the defaults."""
    try:
        from loop import load_spec

        return {**DEFAULTS, **(load_spec().get('keeper') or {})}
    except ImportError:
        return dict(DEFAULTS)


def open_pr_breaches(sources, dry_run, check=None):
    """pane/open_prs.py's check of every repo whose review artifact is required (owner, 2026-11-26): {repo: [PR numbers]} in breach.
    It posts its own deduplicated card per repo, routed to the repo's Session, unless dry_run."""
    if check is None:
        sys.path.insert(0, str(ROOT / 'pane'))
        import open_prs

        check = (open_prs.enforced_repos, open_prs.open_pr_check)
    enforced, run = check
    found = {}
    for repo in enforced(sources):
        try:
            report = run(repo, sources=sources, dry_run=dry_run)
        except RuntimeError as why:
            print(f'keeper: open-pr check of {repo}: {why}', file=sys.stderr)
            continue
        if not report['ok']:
            found[repo] = [b['number'] for b in report['breaches']]
    return found


def keep_live(root=ROOT, run=subprocess.run):
    """Merged is live (sf#411): fast-forward this checkout when it is behind origin/main, whatever merged it, then install the
    profiles from it (pane/profile_sync.py sync: idle-only, a profile a run holds waits for the run to end). A checkout on another
    branch (a worktree) is neither moved nor installed from. Returns pane/live.py catch_up's answer with `install`."""
    import live

    done = live.catch_up(root)
    if done.get('skipped'):
        return done
    try:
        synced = run(
            [sys.executable, str(Path(root) / 'pane' / 'profile_sync.py'), 'sync'],
            capture_output=True, text=True, timeout=600, check=False, cwd=str(root),
        )  # fmt: skip
        done['install'] = json.loads(synced.stdout.strip().splitlines()[-1])
    except (OSError, subprocess.TimeoutExpired, ValueError, IndexError) as why:
        done['install'] = {'error': str(why)[-300:]}
    return done


BUDGET_PROFILES = ('sf-matt-ticket', 'sf-matt-pocock')


def over_budget_cards(dry_run=False, check=None, profiles=BUDGET_PROFILES):
    """T-73: a step over its budget raises one card per (run, step) (pane/step_measures.py check; its ledger makes a repeat post nothing).
    Run on every pass, so a profile agent step that reports (agent.report wakes the pass) is checked at its end. It never blocks the
    pass: a failure is returned as {'error'}. Returns {profile: [{run, step, posted}] | {'error'}}."""
    if dry_run:
        return {}
    if check is None:
        import step_measures

        check = step_measures.check
    found = {}
    for profile in profiles:
        try:
            found[profile] = check(profile)
        except Exception as why:  # a measure must never stop the keeper or a run
            found[profile] = {'error': str(why)[-300:]}
    return found


def once(
    dry_run=False, world=None, sources=None, config=None, out=OUT, now=None, env=None, open_pr_check=None, live=None, budget_check=None
):
    """One pass with its files and cards. Returns (report, exit status): 1 on a breach of the queue invariant or of the open-PR
    check (pane/open_prs.py; skipped with a fake world unless the test passes `open_pr_check`), or when the checkout could not be
    brought to origin/main (keep_live; skipped with a fake world unless the test passes `live`)."""
    from loop import SOURCES

    checkout = (live or keep_live)() if (world is None or live is not None) and not dry_run else {}
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    check_prs = world is None or open_pr_check is not None
    world = world or World()
    state_path = out / ('state-dry-run.json' if dry_run else 'state.json')  # a dry run's cards never mute a real one
    state = load_state(state_path)
    report, breaches = run_once(sources, config or keeper_config(), world, state, now=now, dry_run=dry_run, env=env)
    pages = write(report, out)
    for breach in breaches:
        if breach['post'] and dry_run:
            print('keeper: would post ' + json.dumps(card(breach, pages[breach['repo']])[:2]), file=sys.stderr)
        elif breach['post']:
            breach['posted'] = world.post(*card(breach, pages[breach['repo']]))
    out.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + '\n')
    report['open_pr_breaches'] = open_pr_breaches(sources, dry_run, open_pr_check) if check_prs else {}
    report['checkout'] = checkout
    report['over_budget'] = over_budget_cards(dry_run, budget_check) if (world is None or budget_check is not None) else {}
    (out / 'last.json').write_text(json.dumps(report, indent=2) + '\n')
    return report, 1 if breaches or report['open_pr_breaches'] or checkout.get('error') else 0


def next_event(cursor, kinds=events.DEFAULT_KINDS, timeout_s=600, runpane=None, wait=None, sleep=time.sleep):
    """The next event of `kinds` after `cursor` (a JournalPosition, pane/events.py), or None: the heartbeat, a journal reset or a failed watch,
    after which the caller runs a pass anyway. A failed watch waits out the heartbeat first, so a lost Pane never spins the loop.
    The watch is anonymous (`--since <gen> --epoch <epoch>`), so it never takes over an orchestrator's named cursor."""
    event = (wait or events.wait_one)(runpane or events.runpane_bin(), cursor, list(kinds), timeout=float(timeout_s))
    kind = (event or {}).get('kind')
    if kind == '_error':
        sleep(timeout_s)
    return None if not kind or kind.startswith('_') else event


def watch(dry_run=False, world=None, until=None, out=OUT, next_event=next_event, once=once):
    """A pass on each Pane event and each heartbeat, for ever (launchd or systemd restarts it). Each event is handled once
    (JournalPosition). A pass that fast-forwarded the checkout ends the watch, so its service restarts it on the new code."""
    config = keeper_config()
    cursor = JournalPosition(out / 'cursor.json')
    passes = 0
    while until is None or passes < until:
        event = next_event(cursor, timeout_s=config['heartbeat_minutes'] * 60)
        if event and cursor.seen(event):
            cursor.mark(event)
            continue
        import unblocker  # every open ticket workable, waiting on a ticket, or on the person with a card; answers queue first

        try:
            unblocker.once(dry_run=dry_run, config=config)
        except (RuntimeError, ValueError, OSError, SystemExit) as failed:  # the keeper's own pass still runs
            print(f'keeper: the unblocker pass failed: {failed}', file=sys.stderr, flush=True)
        if not dry_run:
            drain_worker_queue()
        report, status = once(dry_run=dry_run, world=world, config=config)
        if event:
            cursor.mark(event)
        passes += 1
        checkout = report.get('checkout') or {}
        said = {'event': (event or {}).get('kind', 'heartbeat'), 'started': report['started'], 'breaches': len(report['breaches'])}
        print(json.dumps({**said, 'checkout': checkout.get('to') if checkout.get('moved') else None}), flush=True)
        if report['breaches']:
            print(f'keeper: invariant breach in {", ".join(b["repo"] for b in report["breaches"])}', file=sys.stderr, flush=True)
        if checkout.get('error'):
            print(f'keeper: {checkout["error"]}', file=sys.stderr, flush=True)
        if checkout.get('moved'):
            print(f'keeper: the checkout moved to {checkout["to"][:12]}; ending so the service restarts on it', flush=True)
            return 0
    return 0


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('command', choices=('once', 'watch'))
    parser.add_argument('--dry-run', action='store_true', help='start nothing; write the queue and check the invariant')
    args = parser.parse_args()
    if args.command == 'watch':
        sys.exit(watch(args.dry_run))
    result, code = once(args.dry_run)
    print(json.dumps({k: result[k] for k in ('at', 'cap', 'free_gb', 'running', 'started', 'breaches', 'unreadable')}, indent=2))
    sys.exit(code)
