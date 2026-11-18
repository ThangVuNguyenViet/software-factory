"""What the ticket loop's scripts share: the tickets, the proposal and the owner's review list. No model; GitHub is read through REST
only (loop/scripts/ghcache.py: ETags, the shared quota floor, backoff; GraphQL's quota ran out on 2026-11-12 and stopped every run),
the work in progress through the harness in use (harness.py: ao, claude-project or none).
The loop never edits a ticket. With loop.yaml `autostart.launch: true` it starts the next unblocked tickets itself, within `autostart`'s room;
with `launch: false` nothing starts without the owner's `start <n>`. A started ticket is whatever the harness starts (launch.py).
A ticket's status comes from its GitHub issue. A legacy ticket file counts only while no issue carries it."""
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ghcache  # noqa: E402
import pr_tickets  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SKILL = Path(__file__).resolve().parents[1]
DONE = {'resolved', 'done', 'closed', 'wontfix'}
# A ticket on its way: built and waiting on the owner, so work that needs it can stack on its branch.
BUILT = {'in-review'}
OWNER = {'needs-info', 'ready-for-human', 'in-review'}
# The loop's live sessions at once (owner, 2026-11-12: autostart within max 4). Config and LOOP_MAX_ACTIVE may lower it, never raise it.
HARD_CAP = 4
MAX_ACTIVE = min(HARD_CAP, int(os.environ.get('LOOP_MAX_ACTIVE', str(HARD_CAP))))


def max_running(autostart=None):
    """How many of the loop's sessions may run at once: loop.yaml's autostart.max_running or LOOP_MAX_ACTIVE, never above HARD_CAP."""
    wanted = os.environ.get('LOOP_MAX_ACTIVE') or (autostart or {}).get('max_running') or HARD_CAP
    return max(0, min(HARD_CAP, int(wanted)))
# A ticket or effort untouched for longer than this may no longer say what is true.
STALE_DAYS = 14
FIELD = re.compile(r'^(Status|Type|Blocked by):[ \t]*(.*)$')
SOURCES = Path(os.environ.get('TICKET_SOURCES') or SKILL / 'ticket-sources.json')
GITHUB_REPOSITORY = re.compile(r'github\.com[/:]([\w.-]+)/([\w.-]+?)(?:\.git)?$')
# An issue titled like this carries legacy ticket n: its state decides, and the file's Status line is ignored.
LEGACY_TITLE = re.compile(r'\(ticket (\d+)\)\s*$', re.I)
# The labels the loop reads, those that hold a ticket back first: an issue carrying one of them does not start.
ISSUE_STATUSES = ('parked', 'needs-info', 'ready-for-human', 'ready-for-agent')
# Closing keywords GitHub links a PR to the issue it closes by (its body's "Closes #n").
CLOSES = re.compile(r'\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b', re.I)


def state():
    return json.load(sys.stdin)['state']


def finish(**outputs):
    json.dump(outputs, sys.stdout)


def on_github(source):
    """Owner and name of a source's repository: this one's placeholders, which `gh` fills in, or its remote's. None when it is not on GitHub."""
    if 'remote' not in source:
        return ('{owner}', '{repo}')
    match = GITHUB_REPOSITORY.search(source['remote'])
    return match.groups() if match else None


class Repo(str):
    """owner/name of a source, for the cache's keys and the REST paths, and where `gh` runs. This checkout's own repository stays
    `{owner}/{repo}`, which gh fills in from the checkout's origin remote."""

    root = None


def repo_slug(owner_name, root):
    repo = Repo('/'.join(owner_name))
    repo.root = root
    return repo


def rest(repo, path, max_pages=50):
    """Every item at a REST path through ghcache. A GitHub it cannot read stops the run: an empty proposal would read as nothing to
    do, and a closed ticket as still open."""
    try:
        return ghcache.get_all(repo, path, max_pages, cwd=getattr(repo, 'root', None))[0]
    except (ghcache.RateLimited, RuntimeError, ValueError) as failed:
        raise SystemExit(f"loop: could not read GitHub's issues: {failed}") from None


def open_issues(repo):
    """The open issues carrying a label the loop reads, oldest first. REST joins labels with AND, so one list per label."""
    found = {}
    for name in ('needs-info', 'ready-for-human', 'ready-for-agent'):
        for issue in rest(repo, f'repos/{repo}/issues?state=open&labels={name}&sort=created&direction=asc&per_page=100'):
            if 'pull_request' not in issue:
                found[issue['number']] = issue
    return [found[number] for number in sorted(found)]


def closing_branches(repo):
    """The head branch of each open PR, by the issue number its body closes ("Closes #n")."""
    branches = {}
    for pull in rest(repo, f'repos/{repo}/pulls?state=open&sort=created&direction=asc&per_page=100'):
        for number in CLOSES.findall(pull.get('body') or ''):
            branches.setdefault(int(number), pull['head']['ref'])
    return branches


def blockers(repo, issue, branches):
    """The open issues blocking `issue`, each with the branch of the open PR that closes it, if any. Asked only when GitHub's summary
    says the issue is blocked."""
    if not (issue.get('issue_dependencies_summary') or {}).get('blocked_by'):
        return []
    found = rest(repo, f"repos/{repo}/issues/{issue['number']}/dependencies/blocked_by?per_page=100")
    return [{'number': b['number'], 'branch': branches.get(b['number'])} for b in found if b['state'] == 'open']


def parent_title(repo, issue, titles):
    url = issue.get('parent_issue_url')
    if not url:
        return None
    if url not in titles:
        # The parent's own URL names its repository; this checkout's is asked by placeholder like every other path.
        path = f"repos/{repo}/issues/{url.rstrip('/').rsplit('/', 1)[-1]}"
        titles[url] = (rest(repo, path) or [{}])[0].get('title')
    return titles[url]


def issue_ticket(issue, repo, own, now=None, open_blockers=(), parent=None):
    """One GitHub issue (REST shape) in the shape of a ticket. Only its open blockers count, each with the branch of the open PR that
    closes it, if any."""
    labels = [label['name'] for label in issue['labels']]
    updated = time.mktime(time.strptime(issue['updated_at'], '%Y-%m-%dT%H:%M:%SZ')) - time.timezone
    return {
        'source': 'github', 'repo': repo, 'own': own, 'base': str(ROOT), 'effort': parent or 'GitHub',
        'number': issue['number'], 'path': issue['html_url'], 'title': issue['title'], 'note': '',
        'body': issue.get('body') or '', 'updated_at': issue['updated_at'],
        'status': next(status for status in ISSUE_STATUSES if status in labels),
        'type': next((label.split(':', 1)[1] for label in labels if label.startswith('wayfinder:')), ''), 'blockers': [],
        'assigned': len(issue.get('assignees') or []) > 0, 'updated_days': int(((now or time.time()) - updated) // 86400),
        'open_blockers': list(open_blockers),
    }


def carrying_issues(slug):
    """Which legacy numbers an issue carries, and whether one of those issues is still open."""
    carried = {}
    for issue in rest(slug, f'repos/{slug}/issues?state=all&sort=created&direction=asc&per_page=100'):
        legacy = LEGACY_TITLE.search(issue['title'])
        if legacy and 'pull_request' not in issue:
            state = issue['state'].upper()
            carried[int(legacy.group(1))] = carried.get(int(legacy.group(1))) == 'OPEN' and 'OPEN' or state
    return carried


def with_issue_status(ticket, carried):
    """A legacy file with an issue that carries it: closed means done; open means the issue is the ticket, so the file does not start or wait on anyone."""
    if ticket['number'] not in carried:
        return ticket
    return {**ticket, 'status': 'superseded' if carried[ticket['number']] == 'OPEN' else 'resolved'}


def every_ticket(root=ROOT, sources=None):
    """The issues of every source first, then the legacy ticket files no issue has closed."""
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    issues, carried = [], {}
    for repo, source in sources.items():
        owner_name = on_github(source)
        if not owner_name:
            continue
        slug = repo_slug(owner_name, root)
        found = open_issues(slug)
        branches = closing_branches(slug) if any((i.get('issue_dependencies_summary') or {}).get('blocked_by') for i in found) else {}
        titles = {}
        issues += [
            issue_ticket(issue, repo, 'remote' not in source, open_blockers=blockers(slug, issue, branches), parent=parent_title(slug, issue, titles))
            for issue in found
        ]
        carried[repo] = carrying_issues(slug)
    return issues + [with_issue_status(t, carried.get(t['repo'], {})) for t in tickets(root, sources)]


def tickets(root=ROOT, sources=None):
    """Every legacy ticket file of every source: repo, effort, number, path, status word, status note, type, blockers.
    A source with a `checkout` is another repository, read as that checkout stands; its path is absolute. One not on this machine lists nothing."""
    found = []
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    locations = [(repo, Path(s['checkout']).expanduser() if 'checkout' in s else Path(root), tracker) for repo, s in sources.items() for tracker in s['trackers']]
    for repo, base, tracker in locations:
        for path in sorted(Path(base, tracker).glob('*/issues/*.md')):
            number = re.match(r'(\d+)-', path.name)
            if not number:
                continue
            fields = {}
            for line in path.read_text(errors='replace').splitlines()[:20]:
                match = FIELD.match(line)
                if match:
                    fields.setdefault(match.group(1), match.group(2).strip())
            status = fields.get('Status', '')
            found.append({
                'source': 'file', 'repo': repo, 'base': str(base), 'effort': path.parent.parent.name, 'number': int(number.group(1)),
                'path': str(path if base != Path(root) else path.relative_to(root)),
                'title': next((l[2:].strip() for l in path.read_text(errors='replace').splitlines() if l.startswith('# ')), path.stem),
                'status': (status.split() or [''])[0].lower().rstrip('.,;:('), 'note': status,
                'type': fields.get('Type', ''), 'blockers': [int(n) for n in re.findall(r'\d+', fields.get('Blocked by', ''))],
            })
    return found


def label(ticket):
    """How the owner tells tickets apart: `repo#n` for an issue, `repo ticket file n` for a legacy file. A file no issue carries
    can share its number with an unrelated issue of the same repository."""
    if ticket.get('source', 'file') == 'file':
        return f"{ticket['repo']} ticket file {ticket['number']}"
    return f"{ticket['repo']}#{ticket['number']}"


def blocker(ticket, every):
    """The ticket another one names: the same effort first, then the only one with that number."""
    same = [t for t in every if t['effort'] == ticket['effort'] and t['number'] == ticket['blocker_number']]
    if same:
        return same[0]
    anywhere = [t for t in every if t['number'] == ticket['blocker_number']]
    return anywhere[0] if len(anywhere) == 1 else None


def branch_of(ticket):
    match = re.search(r'branch ([\w./-]+)', ticket['note'])
    return match.group(1) if match else None


def worktree_listing(root=ROOT):
    run = subprocess.run(['git', '-C', str(root), 'worktree', 'list', '--porcelain'], text=True, capture_output=True)
    return run.stdout if run.returncode == 0 else ''


def lane_pattern(lane):
    """A lane in loop.yaml is a pattern, or `{match: <pattern>, project: <harness project>}`."""
    return lane['match'] if isinstance(lane, dict) else lane


def lane_project(lanes, name, default='software-factory'):
    """The harness project a lane's `propose` session runs in."""
    lane = (lanes or {}).get(name)
    return lane.get('project', default) if isinstance(lane, dict) else default


def lane_of(ticket, lanes):
    """The workstream a ticket belongs to, by loop.yaml's `lanes` patterns over its repo, effort and title; None when no lane names it."""
    text = f"{ticket['repo']} {ticket.get('effort', '')} {ticket.get('title', '')}"
    return next((lane for lane, pattern in (lanes or {}).items() if re.search(lane_pattern(pattern), text)), None)


def parked(tickets, patterns):
    """Splits tickets into those in scope and those a `park` pattern holds back (out of the POC's scope, or needing the owner)."""
    keep, held = [], []
    for ticket in tickets:
        (held if any(re.search(pattern, ticket['title']) for pattern in patterns or []) else keep).append(ticket)
    return keep, held


def not_running(tickets, running):
    """The tickets nothing running works on: one with a session is taken, so the owner's list does not offer it again."""
    return [t for t in tickets if f"{t['repo']}#{t['number']}" not in running]


def autostart_tasks(proposed, running, autostart, agent):
    """The tasks the loop starts by itself: the proposal's tickets taken one lane at a time in turn, then one `propose` task for each lane
    with nothing to start and nothing running, all within the room `max_running` leaves. A ticket already running is not started twice."""
    room = max(0, max_running(autostart) - len(running))
    lanes = autostart.get('lanes') or {}
    by_lane = {}
    for ticket in proposed:
        if f"{ticket['repo']}#{ticket['number']}" not in running:
            by_lane.setdefault(lane_of(ticket, lanes), []).append(ticket)
    picked = []
    while room > len(picked) and any(by_lane.values()):
        for queue in by_lane.values():
            if queue and room > len(picked):
                picked.append(queue.pop(0))
    tasks = tasks_for(picked, agent)
    busy = {lane_of(t, lanes) for t in proposed} | {name.split(':', 1)[1] for name in running if name.startswith('propose:')}
    busy |= {lane_of({'repo': name.split('#')[0], 'title': ''}, lanes) for name in running if '#' in name}
    for lane in lanes:
        if lane not in busy and room > len(tasks):
            tasks.append({'step': 'propose', 'template': agent['propose']['template'], 'lane': lane, 'project': lane_project(lanes, lane)})
    return tasks


def sweep(every, active=None):
    """Which tickets can start now, with room for what `active` (the loop's running work) leaves. A blocker that is done clears a ticket; one that is built (in review) lets it stack on its branch.
    Issue and file numbers overlap, so a file's blockers are looked up among files only; an issue's come from GitHub."""
    files = [t for t in every if t.get('source', 'file') == 'file']
    startable, waiting = [], []
    names = {}
    for ticket in every:
        if ticket['status'] != 'ready-for-agent':
            continue
        if ticket.get('source') == 'github':
            if ticket['assigned']:
                continue
            blocked_by = [found['number'] for found in ticket['open_blockers'] if not found['branch']]
            built = [found for found in ticket['open_blockers'] if found['branch']]
            stack_on = built[0]['branch'] if built else None
            why = f"{built[0]['number']} is built on {stack_on}" if built else 'Nothing open blocks it'
            (waiting if blocked_by else startable).append({**ticket, 'stack_on': stack_on, 'blocked_by': blocked_by, 'why': why})
            continue
        stack_on, blocked_by = None, []
        for number in ticket['blockers']:
            found = blocker({**ticket, 'blocker_number': number}, files)
            if found and found['status'] in DONE:
                names.setdefault(ticket['path'], []).append(f'{number} is {found["status"]}')
                continue
            if found and found['status'] in BUILT and branch_of(found) and stack_on is None:
                stack_on = branch_of(found)
                names.setdefault(ticket['path'], []).append(f'{number} is built on {stack_on}')
                continue
            blocked_by.append(number)
        why = 'Nothing blocks it' if not ticket['blockers'] else 'Its blockers are cleared: ' + ', '.join(names.get(ticket['path'], []))
        (waiting if blocked_by else startable).append({**ticket, 'stack_on': stack_on, 'blocked_by': blocked_by, 'why': why})
    active = 0 if active is None else active
    room = max(0, MAX_ACTIVE - active)
    return {'startable': startable, 'queue': startable[:room], 'held_for_room': len(startable[room:]), 'waiting': waiting, 'active': active}


def days_since_commit(base, path, now=None):
    """Whole days since a commit last touched a path, or None when no commit has."""
    run = subprocess.run(['git', '-C', str(base), 'log', '-1', '--format=%ct', '--', str(path)], text=True, capture_output=True)
    stamp = run.stdout.strip()
    return int(((now or time.time()) - int(stamp)) // 86400) if stamp else None


def pull_requests(root=ROOT, sources=None):
    """Every recent PR of every source repository, once per event, each tagged with its source's `repo`: a ticket's PR may live in another
    repository than this one. None when GitHub cannot be read, so a signal says unknown instead of none."""
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    found = []
    for repo, source in sources.items():
        owner_name = on_github(source)
        if not owner_name:
            continue
        try:
            slug = repo_slug(owner_name, root)
            pulls = ghcache.get_all(slug, f'repos/{slug}/pulls?state=all&sort=created&direction=desc&per_page=100', max_pages=3, cwd=root)[0]
        except (SystemExit, ghcache.RateLimited, RuntimeError, ValueError):
            return None
        found += [
            {'number': p['number'], 'state': 'MERGED' if p.get('merged_at') else p['state'].upper(), 'title': p['title'],
             'body': p.get('body') or '', 'headRefName': p['head']['ref'], 'repo': repo, 'url': p.get('html_url') or ''}
            for p in pulls
        ]
    return found


def mentions(pull, ticket):
    """Whether a PR names this ticket. Numbers repeat between repositories and efforts, so a bare number never counts."""
    number = ticket['number']
    if ticket.get('source') == 'github':
        # Read as bin/sdlc-check reads it (pr_tickets.py). A PR in the ticket's own repository names it by `Closes #n` or `Ticket: n`;
        # one elsewhere only by `<repo>#n` or its loop branch. A PR without a `repo` tag is this repository's.
        home = pull.get('repo', ticket['repo'] if ticket['own'] else '\0')
        return pr_tickets.key(ticket['repo'], number) in pr_tickets.named(pull.get('title'), pull.get('body'), pull.get('headRefName'), home)
    text = ' '.join(str(pull.get(key) or '') for key in ('title', 'body', 'headRefName'))
    names = [rf'{ticket["repo"]}#{number}\b', rf'loop/{ticket["repo"]}/{number}\b', re.escape(Path(ticket['path']).stem)]
    if not Path(ticket['path']).is_absolute():
        names.append(rf'\b[Tt]icket:? {number}\b')
    return any(re.search(name, text) for name in names)


def with_signals(ticket, pulls, ticket_days, effort_days):
    """A startable ticket with what the owner needs to judge it: its age, its effort's age and any PR that names it."""
    named = [p for p in pulls or [] if mentions(p, ticket)]
    return {**ticket, 'ticket_days': ticket_days, 'effort_days': effort_days, 'pulls_known': pulls is not None,
            'open_pulls': [p['number'] for p in named if p['state'] == 'OPEN'], 'merged_pulls': [p['number'] for p in named if p['state'] == 'MERGED'],
            **continuation(ticket, named)}


def continuation(ticket, pulls):
    """{'continue_pr': ...} when an open PR already carries the ticket: its start works on that PR's branch, never a new one
    (software-factory#228). The oldest open PR wins; {} when none does."""
    carriers = sorted((p for p in pulls or [] if p['state'] == 'OPEN' and mentions(p, ticket)), key=lambda p: p['number'])
    if not carriers:
        return {}
    pull = carriers[0]
    return {'continue_pr': {'number': pull['number'], 'repo': pull.get('repo', ticket['repo']), 'branch': pull['headRefName'], 'url': pull.get('url', '')}}


def superseded(pulls, issue_of):
    """The open PRs whose work already landed or is no longer wanted, each with why, for needs-review.md: their ticket was carried by
    another, merged PR, or their ticket is closed. Such a PR is closed, never rebased (software-factory#228). `issue_of(repo, n)` is the
    issue as REST shows it, or None when it cannot be read; a PR that names no ticket by name falls back to its first bare `#n`."""
    found = []
    merged = [p for p in pulls or [] if p['state'] == 'MERGED']
    for pull in (p for p in pulls or [] if p['state'] == 'OPEN'):
        home = pull['repo']
        tickets = pr_tickets.named(pull['title'], pull['body'], pull['headRefName'], home)
        tickets = tickets or [t for t in [pr_tickets.first_bare(pull['title'], pull['body'], home)] if t]
        reason = None
        for repo, number in tickets:
            by = [p for p in merged if (repo, number) in pr_tickets.named(p['title'], p['body'], p['headRefName'], p['repo'])]
            if by:
                reason = f"its ticket {repo}#{number} was carried by merged PR {by[0]['url'] or by[0]['number']}"
                break
            issue = issue_of(repo, number)
            if issue and not issue.get('pull_request') and issue.get('state') == 'closed':
                reason = f"its ticket {repo}#{number} is closed ({issue.get('state_reason') or 'closed'})"
                break
        if reason:
            found.append({'number': pull['number'], 'repo': home, 'url': pull.get('url', ''), 'title': pull['title'], 'reason': reason})
    return found


def issue_reader(sources, root=ROOT):
    """issue_of(repo, n) for superseded(): the issue through ghcache, None for a repository off GitHub or a read that failed."""
    slugs = {name.lower(): on_github(source) for name, source in sources.items()}

    def issue_of(repo, number):
        owner_name = slugs.get(repo)
        if not owner_name:
            return None
        slug = repo_slug(owner_name, root)
        try:
            return ghcache.get_json(slug, f'repos/{slug}/issues/{number}', max_age=600)[0]
        except (ghcache.RateLimited, RuntimeError, ValueError):
            return None

    return issue_of


def stale_reasons(ticket):
    reasons = []
    if (ticket['ticket_days'] or 0) > STALE_DAYS:
        reasons.append(f"{'issue' if ticket.get('source') == 'github' else 'file'} untouched for {ticket['ticket_days']} days")
    if (ticket['effort_days'] or 0) > STALE_DAYS:
        reasons.append(f"effort idle for {ticket['effort_days']} days")
    if ticket['merged_pulls']:
        reasons.append('merged PR ' + ', '.join(str(n) for n in ticket['merged_pulls']) + ' names it')
    return reasons


def proposal(startable, pulls, days=days_since_commit):
    """Splits what can start into the ranked proposal and the tickets whose status may be out of date. The factory comes first as listed in the sources; then the most recently active."""
    fresh, stale = [], []
    for ticket in startable:
        if ticket.get('source') == 'github':
            ticket = with_signals(ticket, pulls, ticket['updated_days'], None)
        else:
            base = Path(ticket['base'])
            path = Path(ticket['path'])
            ticket = with_signals(ticket, pulls, days(base, path), days(base, path.parent.parent))
        reasons = stale_reasons(ticket)
        (stale if reasons else fresh).append({**ticket, 'stale_because': reasons})
    order = {repo: index for index, repo in enumerate(dict.fromkeys(t['repo'] for t in startable))}
    fresh.sort(key=lambda t: (order[t['repo']], t['effort_days'] or 0, t['ticket_days'] or 0, t['number']))
    return fresh, stale


def signal_text(ticket):
    pulls = ('open PR ' + ', '.join(str(n) for n in ticket['open_pulls'])) if ticket['open_pulls'] else ('no open PR' if ticket['pulls_known'] else 'PRs unknown')
    branch = f"branch to stack on {ticket['stack_on']}" if ticket.get('stack_on') else 'no branch to stack on'
    if ticket.get('source') == 'github':
        return f"Issue updated {ticket['ticket_days']} days ago, {pulls}, {branch}."
    return f"File changed {ticket['ticket_days']} days ago, effort {ticket['effort_days']} days ago, {pulls}, {branch}."


def start_tasks(wanted, every, agent, pulls=None):
    """The `start` tasks for what the owner named: `469`, or `software-factory#469` where the number repeats. Anything that cannot start now is refused.
    A ticket an open PR in `pulls` already carries starts on that PR's branch (`continue_pr`)."""
    startable = sweep(every, 0)['startable']
    picked = []
    for name in wanted:
        repo, _, number = name.rpartition('#')
        found = [t for t in startable if str(t['number']) == number and repo in ('', t['repo'])]
        # An issue and a legacy file of one repository can share a number; the issue is the one a new answer means.
        issues = [t for t in found if t.get('source') == 'github']
        found = issues if len(issues) == 1 else found
        if len(found) != 1:
            raise SystemExit(f"run_loop: {name} cannot start: {'more than one ticket has that number; name it as <repo>#<number>' if found else 'it is not a ticket that can start now'}")
        picked.append({**found[0], **continuation(found[0], pulls)})
    return tasks_for(picked, agent)


def checkouts(root=ROOT):
    """This checkout and every worktree of it that is still on disk: review pages are built inside the worktree that holds the PR (#437)."""
    folders = [Path(line[len('worktree '):]) for line in worktree_listing(root).splitlines() if line.startswith('worktree ')]
    return [Path(root)] + [folder for folder in folders if folder.resolve() != Path(root).resolve() and folder.is_dir()]


PR_READY = ROOT / 'libexec' / 'pr-ready'


def page_repo(folder):
    """owner/name of the GitHub repository whose checkout holds the review folder, or None."""
    url = subprocess.run(['git', '-C', str(folder), 'remote', 'get-url', 'origin'], text=True, capture_output=True).stdout.strip()
    match = GITHUB_REPOSITORY.search(url)
    return '/'.join(match.groups()) if match else None


def pr_ready(repo, pr, page=None):
    """None when bin/ship pr-ready says the PR may be shown (open, CLEAN on GitHub, the page at its head), else its one-line reason."""
    number = str(pr).rstrip('/').rsplit('/', 1)[-1]
    if not repo or not number.isdigit():
        return f'cannot tell which PR this page is for ({repo or "no GitHub remote"}, PR {pr})'
    done = subprocess.run([sys.executable, str(PR_READY), repo, number, *(['--page', str(page)] if page else [])],
                          text=True, capture_output=True)
    said = (done.stderr or done.stdout).strip().splitlines()
    return None if done.returncode == 0 else (said[-1] if said else f'pr-ready exited {done.returncode}')


def pending_pages(root=ROOT, everywhere=True, pulls=None, ready=None):
    """Review pages the owner has not answered, in this checkout and its worktrees, once per page: no copy has a merged.json beside it,
    and its PR is not merged or closed on GitHub (a merge there writes no merged.json). With `ready(folder, pr, page)` (pr_ready through
    page_repo in the loop) a page whose PR GitHub cannot merge as it is gets `blocked`, its reason, so it is never offered to ship."""
    copies = {}
    # Every source repository on this machine: its review pages are in its own checkout and the worktrees of it.
    roots = [Path(root)] + [Path(s['checkout']).expanduser() for s in (json.loads(SOURCES.read_text()).values() if everywhere else []) if 'checkout' in s]
    folders = [folder for base in roots if base.is_dir() for folder in checkouts(base)] if everywhere else [Path(root)]
    for folder in dict.fromkeys(folders):
        for request in sorted(Path(folder, 'plans/reports').glob('ship-*/request.json')):
            copies.setdefault(request.parent.name, []).append(request)
    finished = {p['number'] for p in pulls or [] if p.get('state') in ('MERGED', 'CLOSED')}
    pages = []
    for requests in copies.values():
        if any(Path(r.parent, 'merged.json').exists() for r in requests):
            continue
        try:
            data = json.loads(requests[0].read_text())
        except ValueError:
            data = {}
        if data.get('pr') in finished or str(data.get('pr')) in {str(n) for n in finished}:
            continue
        page = {'report': str(requests[0].parent), 'summary': data.get('summary', ''), 'commit': str(data.get('commit', ''))[:9], 'pr': data.get('pr')}
        if ready:
            approval = requests[0].parent / 'approval.md'
            blocked = ready(requests[0].parent, data.get('pr'), approval if approval.exists() else None)
            if blocked:
                page['blocked'] = blocked
        pages.append(page)
    return pages


ISSUE_URL = re.compile(r'github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)')


def linked(ticket):
    """The ticket as the owner reads it: its GitHub link when it is an issue (sdlc.json: every ticket mentioned is a link), else its label."""
    path = ticket.get('path') or ''
    return f'[{label(ticket)}]({path})' if ticket.get('source') == 'github' and ISSUE_URL.search(path) else label(ticket)


LEFT_OUT = 'Left out of '


def blocking(gaps):
    """The start items a ticket lacks, without the brief lines it leaves out (those are a note, sf#205)."""
    return [x for x in gaps if not x.startswith(LEFT_OUT)]


def start_gaps(tickets, run=subprocess.run):
    """{label: [what the ticket lacks before `start <n>`]} from `bin/sdlc check --gate start`, read on the ticket on GitHub. A ticket
    with nothing missing, a legacy file, or an answer GitHub could not give (exit 2) gets no entry."""
    gaps = {}
    for ticket in tickets:
        found = ISSUE_URL.search(ticket.get('path') or '') if ticket.get('source') == 'github' else None
        if not found:
            continue
        done = run([sys.executable, str(ROOT / 'bin/sdlc'), 'check', '--gate', 'start', '--repo', found.group(1), '--ticket', found.group(2)],
                   capture_output=True, text=True, check=False)
        missing = [line[2:].strip() for line in done.stdout.splitlines() if line.startswith('- ')] if done.returncode == 1 else []
        # sf#205: the brief lines of the ticket's use case that no open ticket covers. A note for the owner; it blocks nothing.
        missing += [line.split(' no open ticket')[0].strip() for line in done.stdout.splitlines() if line.startswith('Left out of ')]
        if missing:
            gaps[label(ticket)] = missing
    return gaps


def start_refusal(ticket, run=subprocess.run):
    """What an issue lacks before it may start, from `bin/sdlc check --gate start` (SDLC_CHECK replaces the check); [] when it may, or for
    a legacy file, which has no such gate. A check that cannot answer refuses too: nothing starts on an unchecked ticket."""
    if ticket.get('source') != 'github':
        return []
    found = ISSUE_URL.search(ticket.get('path') or '')
    repo, number = (found.group(1), found.group(2)) if found else (ticket['repo'], str(ticket['number']))
    check = os.environ.get('SDLC_CHECK') or str(ROOT / 'libexec' / 'sdlc-check')
    try:
        done = run([check, '--gate', 'start', '--repo', repo, '--ticket', number], capture_output=True, text=True, check=False)
    except OSError as failed:
        return [f'bin/sdlc check could not run ({failed})']
    if done.returncode == 0:
        return []
    missing = [line[2:].strip() for line in done.stdout.splitlines() if line.startswith('- ')]
    said = (done.stderr or done.stdout).strip().splitlines()
    return missing or [said[-1] if said else f'bin/sdlc check --gate start exited {done.returncode}']



def script_notes(notes):
    """What the ship, merge and ready-gate scripts said about each PR (ledger.notes), where a PR comment used to say it: no script posts
    one (owner, 2026-11-17), so the agent relays these from this list."""
    if not notes:
        return []
    lines = ['', '### From the ship scripts', '', 'What a PR comment used to say; nothing is posted on GitHub.', '']
    for note in notes:
        text = ' '.join(str(note['text']).split())
        head = f", `{note['head'][:9]}`" if note.get('head') else ''
        lines.append(f"- [{note['repo']}#{note['pr']}](https://github.com/{note['repo']}/pull/{note['pr']}) ({note['kind']}{head}): {text}")
    return lines


def review_list(every, pages, proposed=(), stale=(), held=(), running=(), room=None, to_close=(), not_checked=(), with_agent=0, gaps=None,
                notes=(), superseded_pulls=()):  # fmt: skip
    """The one list the owner reads, as a status: a BLUF line and the owner's request first, then the State (pages to approve,
    tickets that wait on the owner, what is running) and Next (what could start or close). scripts/check-update.mjs --kind status passes it."""
    waiting = [t for t in every if t['status'] in OWNER]
    # A page whose PR conflicts with its base, or shows an older head, is never offered to ship (bin/ship pr-ready).
    held_back = [p for p in pages if p.get('blocked')]
    pages = [p for p in pages if not p.get('blocked')]
    lines = [f'BLUF: {plural(len(pages), "review page")} to ship, {plural(len(waiting), "ticket")} waiting on you, '
             f'{plural(len(proposed), "ticket")} ready to start' + (f', {plural(len(to_close), "ticket")} proposed to close.' if to_close else '.'),
             'R: owner: press Merge on each review page (its local Merge link), or request changes on the PR; answer `start <n>` to start a ticket sooner'
             + ('; reply the `close` line to close a proposed ticket.' if to_close else '.'),
             '', '## State', '']
    lines += [f"- **Ship?** {p['summary'] or p['report']} (PR {p['pr']}, {p['commit']})" for p in pages] or ['- No review pages waiting.']
    if held_back:
        lines += ['', '### Not ready to ship', '', 'bin/ship pr-rebase brings these up to date; each comes back here once GitHub says it merges cleanly.', '']
        lines += [f"- {p['summary'] or p['report']} (PR {p['pr']}): {p['blocked']}" for p in held_back]
    lines += script_notes(notes)
    if superseded_pulls:
        lines += ['', '### Superseded PRs', '', 'Their work landed through another PR or is no longer wanted: close each one, never rebase it.', '']
        lines += [f"- [{p['repo']}#{p['number']}]({p['url']}): {p['title']}. {p['reason'][0].upper()}{p['reason'][1:]}." for p in superseded_pulls]
    if waiting or to_close:
        lines += ['', '### Waiting on you', '']
        lines += [f"- {t['effort']} #{t['number']}: {t['title']} ({t['status']})" for t in waiting]
        if to_close:
            lines.append(f"- Decide whether to close the {len(to_close)} ticket{'s' * (len(to_close) != 1)} under Propose to close. Nothing is closed without your reply.")
    if running:
        lines += ['', '### Running now', '']
        lines += [f'- {name}' for name in running]
    lines += ['', '## Next', '', '### Ready to start', '']
    lines += ['The loop starts these by itself, in order, one lane at a time, as room frees up'
              + (f' ({room} running at most)' if room else '') + '. Answer `start <n>` to start one sooner.', '']
    gaps = gaps or {}
    lines += [f"{rank}. **{linked(t)}**, {t['effort']}: {t['title']}. {t['why']}. {signal_text(t)}"
              + (f" Before `start`: {'; '.join(blocking(gaps[label(t)]))}." if blocking(gaps.get(label(t), [])) else '')
              + (f" {'; '.join(x for x in gaps.get(label(t), []) if x.startswith(LEFT_OUT))} no open ticket covers."
                 if any(x.startswith(LEFT_OUT) for x in gaps.get(label(t), [])) else '')
              for rank, t in enumerate(proposed, 1)] or ['Nothing can start now.']
    if not_checked:
        later = len(not_checked) - with_agent
        lines += ['', f"Not checked yet, so they stay in Ready to start: {with_agent} wait for the agent's answer (the decision model was unsure or failed)"
                  + (f", {later} for the decision model at the next event" if later else '') + '.']
    lines += close_section(to_close, '###')
    if stale:
        lines += ['', '### Status may be out of date', '', 'These read as ready, but check them before starting one.', '']
        lines += [f"- **{t['number']}** {t['repo']}, {t['effort']}: {t['title']}. {'; '.join(t['stale_because'])}." for t in stale]
    if held:
        lines += ['', '### Parked', '', 'Out of the POC scope or needing you, so the loop never starts them (loop.yaml `autostart.park`).', '']
        lines += [f"- **{t['number']}** {t['repo']}, {t['effort']}: {t['title']}." for t in held]
    return '\n'.join(lines) + '\n'


def plural(count, noun):
    return f'{count} {noun}' + ('' if count == 1 else 's')


def close_command(item, items):
    """What the owner replies to close one proposed ticket: `close <n>`, or its full name when the number is shared among the proposals or is a legacy file's."""
    ticket = item['ticket']
    unique = sum(1 for other in items if other['ticket']['number'] == ticket['number']) == 1
    return f"close {ticket['number']}" if unique and ticket.get('source') == 'github' else f"close {label(ticket)}"


def close_section(to_close, heading='##'):
    """The Propose to close group: each ticket with the reason the loop found. The loop closes nothing; the owner's reply does."""
    if not to_close:
        return []
    lines = ['', f'{heading} Propose to close', '', 'Each of these may be done, replaced or no longer wanted. The loop closes nothing itself: reply with the `close` line to close one.', '']
    lines += [f"- **{label(i['ticket'])}**: {i['ticket']['title']}. {i['reason']} Reply `{close_command(i, to_close)}`." for i in to_close]
    return lines


def load_spec():
    """The loop's definition, loop.yaml."""
    import yaml
    return yaml.safe_load((SKILL / 'loop.yaml').read_text())


def tasks_for(queue, agent):
    """The `start` tasks for tickets the owner named."""
    return [{'step': 'start', 'template': agent['start']['template'], 'ticket': ticket} for ticket in queue]
