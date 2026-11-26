"""Every open PR has its review page and a card waiting on the person, in code (owner, 2026-11-26: eleven open PRs had neither).

    open_pr_check(repo, ...) -> report      the one checker: the ship gate step, `pane/steps/open-pr-check` and the queue keeper
                                            (loop/scripts/keeper.py `open_pr_breaches`, each pass) all run it

For each open, non-draft PR of a repository whose review artifact is required, it requires
  - a review page for the PR's current head, or for the same diff (the patch-id in the page's review-key stamp, sf#398): found
    through the ship ledger's page record (reviewed/), the page-opened record in the worker Pane's scratch (pane/page_opened.py,
    sf#390), a waiting card's page link, or the decision record's page; and passing main's checks: no before/after without a slider
    (batch_page.missing_sliders), an archify graph (batch_page.ARCHIFY_MARKER) and a "Built on top of" section;
  - a card waiting on the person for that PR (`runpane autopilot waiting`), or a decision recorded for that head or the same
    patch-id (the ship ledger's decisions/<owner>__<name>#<pr>@<sha>.json, sf#401).
A PR lacking either is a breach. The check then
  - exits non-zero (the ship gate step and the keeper's pass fail);
  - posts ONE attention card per repository to Approvals, listing each PR and what it lacks, routed to the repository's own Session
    (ticket-sources.json `keeper.session`, the keeper's mapping) and never to the caller's Session; the same set is not posted
    again (state in the ship ledger's open-pr-check/);
  - sends a PR with no passing page back to its worker: the Pane holding the PR's branch (pane/branches.py) gets a message in its
    agent tab (`runpane panels submit`), once per head;
  - posts the GitHub commit status `review/page-and-card` on the head: failure on a breach, pending while the person has not
    answered Merge, success once a Merge decision is recorded for that head or patch-id. With the status required by branch
    protection, GitHub merges only after the person's Merge answer.
A repository whose ticket-sources.json entry says `"review_artifact": "optional"` (software-factory, owner 2026-11-26: "a green pass,
the review artifact optional there") is not checked: its own test pass is enough. Draft PRs are exempt everywhere.

gh, runpane and git are called through `World`; OPEN_PR_GH and PANE_RUNPANE_BIN name the binaries (the tests use fakes).
Parses on Python 3.9 (macOS's /usr/bin/python3 under launchd).
"""

import hashlib
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / 'loop' / 'scripts'))

import approvals
import batch_page
import branches
import ledger

SOURCES = ROOT / 'loop' / 'ticket-sources.json'
STATUS = 'review/page-and-card'
OPTIONAL = 'optional'
FORBIDDEN_SESSIONS = ('__orchestration_session_52e69bfb-d8d6-488e-8241-13c22af598f3__',)  # "Fix approval noise in software-factory"
KEY = re.compile(r'<meta name="review-key" content="patch=([0-9a-f]*) inputs=([0-9a-f]*)">')  # batch_page.build_once (sf#398)
BUILT_ON = 'Built on top of'
MERGE = 'Merge'


# Configuration -------------------------------------------------------------------------------------------------------------------


def slug_of(remote):
    text = str(remote or '').strip().removesuffix('.git')
    for prefix in ('https://github.com/', 'git@github.com:', 'ssh://git@github.com/'):
        if text.startswith(prefix):
            rest = text[len(prefix) :].rstrip('/')
            return rest if rest.count('/') == 1 else None
    return None


def load_sources(path=None):
    try:
        return json.loads(Path(path or os.environ.get('TICKET_SOURCES') or SOURCES).read_text())
    except (OSError, ValueError):
        return {}


def source_for(repo, sources):
    """The ticket-sources.json entry of `repo` (owner/name), matched by its remote, else by its key or project name."""
    name = repo.split('/')[-1].lower()
    for key, source in sources.items():
        if (slug_of(source.get('remote')) or '').lower() == repo.lower():
            return source
    for key, source in sources.items():
        if key.lower() == name or str(source.get('project') or '').lower() == name:
            return source
    return {}


def required(source):
    """Whether the repository requires a review page and card on every open PR (all do unless `review_artifact: optional`)."""
    return str(source.get('review_artifact') or 'required').lower() != OPTIONAL


def session_for(source):
    """The repository's own Session (the keeper's mapping: `keeper.session`, else `session`), never a forbidden one."""
    wanted = (source.get('keeper') or {}).get('session') or source.get('session')
    return None if not wanted or wanted in FORBIDDEN_SESSIONS else wanted


def enforced_repos(sources):
    """owner/name of every source on GitHub whose review artifact is required."""
    return [slug_of(s.get('remote')) for s in sources.values() if slug_of(s.get('remote')) and required(s)]


# The world -----------------------------------------------------------------------------------------------------------------------


def clean_env():
    """The environment without the caller's Pane identity, so a card or message never lands in the caller's own Session."""
    return {k: v for k, v in os.environ.items() if not k.startswith('PANE_') or k in ('PANE_RUNPANE_BIN', 'PANE_DIR')}


class World:
    """gh, runpane and git as this checker uses them; tests pass fake binaries through OPEN_PR_GH and PANE_RUNPANE_BIN."""

    def __init__(self, gh=None, runpane=None):
        self.gh = gh or os.environ.get('OPEN_PR_GH') or 'gh'
        self.runpane = runpane or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'

    def _run(self, args, env=None, stdin=None):
        try:
            return subprocess.run(args, capture_output=True, text=True, check=False, timeout=120, env=env, input=stdin)
        except (OSError, subprocess.TimeoutExpired) as why:
            return subprocess.CompletedProcess(args, 127, '', str(why))

    def _json(self, args, env=None):
        done = self._run(args, env=env)
        try:
            return json.JSONDecoder().raw_decode(done.stdout.lstrip())[0], done
        except ValueError:
            return None, done

    def prs(self, repo):
        fields = 'number,title,url,headRefName,headRefOid,isDraft'
        data, done = self._json([self.gh, 'pr', 'list', '--repo', repo, '--state', 'open', '--limit', '200', '--json', fields])
        if data is None:
            raise RuntimeError(f'gh pr list --repo {repo} failed: {(done.stderr or done.stdout).strip()[-300:]}')
        return data

    def diff(self, repo, number):
        done = self._run([self.gh, 'pr', 'diff', str(number), '--repo', repo])
        return done.stdout if done.returncode == 0 else ''

    def waiting(self):
        """The cards waiting on the person (`runpane autopilot waiting`); None when Pane cannot be read."""
        data, _ = self._json([self.runpane, 'autopilot', 'waiting', '--json'], env=clean_env())
        return None if not isinstance(data, dict) else [i for i in data.get('items') or [] if isinstance(i, dict)]

    def worker(self, branch, repo):
        os.environ.setdefault('PANE_RUNPANE_BIN', self.runpane)
        return branches.holder(branch, slug=repo)

    def agent_panel(self, pane_id):
        """The pane's agent tab most recently active, or None."""
        data, _ = self._json([self.runpane, 'panels', 'list', '--pane', pane_id, '--json'], env=clean_env())
        panels = [p for p in (data or {}).get('panels') or [] if p.get('type') == 'terminal' and p.get('agentType')]
        panels.sort(key=lambda p: p.get('lastActiveAt') or '', reverse=True)
        return (panels[0].get('id') or panels[0].get('panelId')) if panels else None

    def submit(self, panel, text):
        args = [self.runpane, 'panels', 'submit', '--panel', panel, '--text', text, '--no-expect-report', '--yes', '--json']
        data, done = self._json(args, env=clean_env())
        return done.returncode == 0 and (data or {}).get('ok') is not False

    def session_caller(self, session):
        """PANE_SESSION_ID and PANE_PANEL_ID of `session`'s orchestrator tab, so the card is that Session's; {} when unknown."""
        data, _ = self._json([self.runpane, 'sessions', 'get', '--session', session, '--json'], env=clean_env())
        found = (data or {}).get('session') or {}
        panel = (found.get('panelIds') or {}).get(found.get('agent') or '')
        return {'PANE_SESSION_ID': found['internalSessionId'], 'PANE_PANEL_ID': panel} if found.get('internalSessionId') and panel else {}

    def notify(self, title, context, links, session=None):
        env = clean_env()
        env.update(self.session_caller(session) if session else {})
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
        data, done = self._json(args, env=env)
        return done.returncode == 0 and isinstance(data, dict) and not data.get('unavailable') and data.get('ok') is not False

    def post_status(self, repo, sha, state, description):
        args = [self.gh, 'api', '-X', 'POST', f'repos/{repo}/statuses/{sha}', '-f', f'state={state}', '-f', f'context={STATUS}',
                '-f', f'description={description[:140]}']  # fmt: skip
        return self._run(args).returncode == 0


# Pure rules ----------------------------------------------------------------------------------------------------------------------


def patch_id(diff):
    """git patch-id --verbatim of a diff, the key batch_page.build_once stamps pages with (sf#398); '' for no diff."""
    if not (diff or '').strip():
        return ''
    done = subprocess.run(['git', 'patch-id', '--verbatim'], input=diff, capture_output=True, text=True, check=False)
    return done.stdout.split()[0] if done.returncode == 0 and done.stdout.split() else ''


def page_problems(text):
    """What a review page lacks against main's checks: [] when it passes."""
    problems = []
    missing = batch_page.missing_sliders(text)
    if missing:
        problems.append(f'before and after with no slider: {", ".join(missing)}')
    if batch_page.ARCHIFY_MARKER not in text:
        problems.append('no archify graph')
    if BUILT_ON not in text:
        problems.append('no "Built on top of" section')
    return problems


def page_is_for(text, head, pid, recorded_sha=None):
    """Whether a page shows this head, or the same diff by its review-key patch-id."""
    stamp = KEY.search(text)
    if pid and stamp and stamp.group(1) == pid:
        return True
    return recorded_sha == head or head[:7] in text


def mentions(item, repo, number):
    """Whether a waiting card is about repo#number: its PR link, or the repository's name next to #number in its words."""
    name = re.escape(repo.split('/')[-1])
    url = re.compile(rf'github\.com/{re.escape(repo)}/pull/{number}\b', re.IGNORECASE)
    words = re.compile(rf'\b{name}\b[^#\n]{{0,16}}#{number}\b', re.IGNORECASE)
    links = item.get('links') or []
    text = ' '.join([item.get('title') or '', item.get('context') or ''] + [str(link.get('url') or '') for link in links])
    return bool(url.search(text) or words.search(text))


def decisions(repo, number):
    """Every decision recorded for repo#number in the ship ledger: [(head sha, record)]."""
    folder = ledger.root() / 'decisions'
    prefix = f'{ledger.slug(repo, number)}@'
    found = []
    for path in sorted(folder.glob(f'{glob_escape(prefix)}*.json')) if folder.is_dir() else []:
        try:
            found.append((path.stem[len(prefix) :], json.loads(path.read_text())))
        except (OSError, ValueError):
            continue
    return found


def glob_escape(text):
    return re.sub(r'([*?\[])', r'[\1]', text)


def decision_for(repo, number, head, pid):
    """The decision recorded for this head, or for the same patch-id (a same-content rebase, sf#403); None."""
    for sha, record in decisions(repo, number):
        same = pid and pid in (record.get('patchId'), record.get('patch_id'), record.get('patch'))
        if sha == head or same:
            return record
    return None


# Finding the page ----------------------------------------------------------------------------------------------------------------


def opened_records(worktree):
    """page-opened.json records in a worker's scratch (pane/page_opened.py), newest first."""
    scratch = Path(worktree) / '.pane' / 'scratch'
    found = list(scratch.glob('page-opened.json')) + list(scratch.glob('*/page-opened.json')) if scratch.is_dir() else []
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    records = []
    for path in found:
        try:
            records.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return records


def page_candidates(repo, pr, worker, cards):
    """[(path, how found, sha the record names or None)] for this PR, best evidence first."""
    out = []
    reviewed = ledger._read(ledger.root() / 'reviewed' / f'{ledger.slug(repo, pr["number"])}.json') or {}
    if isinstance(reviewed, dict):
        for entry in [reviewed] + list(reversed(reviewed.get('history') or [])):
            if entry.get('page'):
                out.append((entry['page'], 'ship ledger page record', entry.get('sha')))
    for record in opened_records(worker['worktreePath']) if worker else []:
        if record.get('page'):
            out.append((record['page'], 'page-opened record', None))
    for card in cards:
        for link in card.get('links') or []:
            path = link.get('path') or ''
            if path.endswith(('.html', '.htm')):
                out.append((path, 'waiting card link', None))
    for _, record in decisions(repo, pr['number']):
        if record.get('page'):
            out.append((record['page'], 'decision record', None))
    seen, unique = set(), []
    for item in out:
        if item[0] not in seen:
            seen.add(item[0])
            unique.append(item)
    return unique


def find_page(repo, pr, pid, worker, cards):
    """{'ok', 'path', 'via', 'problems'}: the first page for this head or diff that passes; else the closest one's problems."""
    tried = []
    for path, via, sha in page_candidates(repo, pr, worker, cards):
        try:
            text = Path(path).read_text(encoding='utf-8', errors='replace')
        except OSError:
            tried.append({'ok': False, 'path': path, 'via': via, 'problems': ['the page file is gone']})
            continue
        if not page_is_for(text, pr['headRefOid'], pid, sha):
            tried.append({'ok': False, 'path': path, 'via': via, 'problems': [f'shows another head, not {pr["headRefOid"][:12]}']})
            continue
        problems = page_problems(text)
        if not problems:
            return {'ok': True, 'path': path, 'via': via, 'problems': []}
        tried.append({'ok': False, 'path': path, 'via': via, 'problems': problems})
    best = next((t for t in tried if not any(p.startswith(('shows another', 'the page file')) for p in t['problems'])), None)
    return best or (tried[0] if tried else {'ok': False, 'path': None, 'via': None, 'problems': ['no review page']})


# The check -----------------------------------------------------------------------------------------------------------------------


def state_path(repo):
    return ledger.root() / 'open-pr-check' / f'{repo.replace("/", "__")}.json'


def load_state(repo):
    try:
        return json.loads(state_path(repo).read_text())
    except (OSError, ValueError):
        return {}


def save_state(repo, state):
    path = state_path(repo)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, indent=1, sort_keys=True) + '\n')


def lacks_of(page, card):
    lacks = []
    if not page['ok']:
        lacks.append('review page: ' + '; '.join(page['problems']))
    if not card['ok']:
        lacks.append('no card waiting on the person and no recorded decision')
    return lacks


def status_of(row):
    if row['lacks']:
        return 'failure', '; '.join(row['lacks'])
    if row['merge']:
        return 'success', 'the person answered Merge for this head'
    return 'pending', "page and card in place; waiting on the person's Merge answer"


def card_text(repo, rows):
    title = f'{repo}: {len(rows)} open PR{"s" if len(rows) != 1 else ""} without a review page or a waiting card'
    lines = [f'#{r["number"]} at {r["head"][:7]}: {", ".join(r["lacks"])}' for r in rows]
    context = '; '.join(lines)
    context = context if len(context) <= 600 else context[:597] + '...'
    links = [{'label': f'PR #{r["number"]}', 'url': r['url']} for r in rows]
    return title, context, links


def send_back_text(repo, row):
    return (
        f'open-pr-check: {repo}#{row["number"]} at head {row["head"][:12]} has no review page that passes '
        f'({"; ".join(row["page"]["problems"])}). Build its review page with pane/batch_page.py (graphs, Built on top of, '
        f'a Now/After slider for each screen), open it with `runpane panels open`, then `runpane report --state ready '
        f'--pr {row["number"]} --head {row["head"]}` so its card can be posted.'
    )


def open_pr_check(repo, world=None, sources=None, dry_run=False, ignore_exemption=False):
    """The check of every open PR of `repo` (owner/name). Returns the report: {repo, exempt, session, prs: [...], breaches: [...],
    card: posted|deduplicated|not posted|None, sent_back: [...], statuses: [...], ok}."""
    sources = load_sources() if sources is None else sources
    source = source_for(repo, sources)
    report = {'repo': repo, 'exempt': False, 'session': session_for(source), 'prs': [], 'breaches': [], 'card': None,
              'sent_back': [], 'statuses': [], 'ok': True}  # fmt: skip
    if not required(source) and not ignore_exemption:
        report['exempt'] = True
        report['why'] = 'review_artifact: optional in ticket-sources.json; a green test pass is enough here'
        return report
    world = world or World()
    waiting = world.waiting()
    if waiting is None:
        report['warning'] = 'Pane did not list the waiting cards; every PR without a recorded decision counts as having no card'
        waiting = []
    for pr in world.prs(repo):
        head = pr['headRefOid']
        row = {
            'number': pr['number'],
            'title': pr.get('title', ''),
            'url': pr.get('url', ''),
            'head': head,
            'draft': bool(pr.get('isDraft')),
        }
        if row['draft']:
            row.update(lacks=[], exempt='draft')
            report['prs'].append(row)
            continue
        pid = patch_id(world.diff(repo, pr['number']))
        cards = [c for c in waiting if mentions(c, repo, pr['number'])]
        worker = world.worker(pr.get('headRefName'), repo)
        decided = decision_for(repo, pr['number'], head, pid)
        row['patch'] = pid
        row['worker'] = worker and {'id': worker['id'], 'name': worker['name']}
        row['page'] = find_page(repo, pr, pid, worker, cards)
        row['card'] = {'ok': bool(cards or decided), 'via': 'waiting card' if cards else ('decision: ' + str(decided.get('pick'))) if decided else None,
                       'ids': [c.get('id') for c in cards]}  # fmt: skip
        row['merge'] = bool(decided and decided.get('pick') == MERGE)
        row['lacks'] = lacks_of(row['page'], row['card'])
        report['prs'].append(row)
    report['breaches'] = [r for r in report['prs'] if r['lacks']]
    report['ok'] = not report['breaches']
    if not dry_run:
        act(repo, report, world)
    return report


def act(repo, report, world):
    """Statuses on changed heads, the send-backs and the one deduplicated card; state kept in the ship ledger."""
    state = load_state(repo)
    posted_status, sent = state.get('statuses', {}), state.get('sent_back', {})
    for row in report['prs']:
        if row.get('draft'):
            continue
        status, description = status_of(row)
        key = f'{row["head"]}:{status}:{hashlib.sha256(description.encode()).hexdigest()[:12]}'
        if posted_status.get(str(row['number'])) != key and world.post_status(repo, row['head'], status, description):
            posted_status[str(row['number'])] = key
            report['statuses'].append({'pr': row['number'], 'state': status})
        if not row['page']['ok'] and sent.get(str(row['number'])) != row['head']:
            panel = world.agent_panel(row['worker']['id']) if row.get('worker') else None
            if panel and world.submit(panel, send_back_text(repo, row)):
                sent[str(row['number'])] = row['head']
                report['sent_back'].append({'pr': row['number'], 'panel': panel})
            else:
                row['lacks'].append(
                    'no worker Pane holds its branch to send the page back to' if not panel else 'the send-back did not reach its worker'
                )
    open_numbers = {str(r['number']) for r in report['prs']}
    state['statuses'] = {k: v for k, v in posted_status.items() if k in open_numbers}
    state['sent_back'] = {k: v for k, v in sent.items() if k in open_numbers}
    if report['breaches']:
        breach_key = hashlib.sha256(
            json.dumps(sorted((r['number'], r['head'], r['lacks']) for r in report['breaches'])).encode()
        ).hexdigest()
        if state.get('card') == breach_key:
            report['card'] = 'deduplicated'
        else:
            title, context, links = card_text(repo, report['breaches'])
            if world.notify(title, context, links, session=report['session']):
                state['card'] = breach_key
                report['card'] = 'posted'
            else:
                report['card'] = 'not posted'
    else:
        state.pop('card', None)
    save_state(repo, state)


def merge_refusal(repo, pr, head, diff='', patch=None, answers=None, sources=None):
    """THE merge check (sf#412): why `repo#pr` must not merge at `head`, or None. Every merge path calls it: bin/ship merge
    (libexec/ship-merge), matt-batch merge and the gh shim (libexec/gh-shim).

    It passes only on a Merge answered by the person for this head, or for an earlier head with the same patch-id (`patch`, else
    `git patch-id` of `diff`): either a decision in the ship ledger whose `by` is the person, or an answered card in Pane's approvals
    (pane/approvals.py; `answers` stands in for them) that links this PR and names that head. Pane has the last word on who answered
    a card the ledger names by its approval id. An answer by Autopilot, the orchestrator or anyone else never merges, nor does one
    whose answerer was not recorded. A repository whose review artifact is optional (software-factory) is exempt: None."""
    if not required(source_for(repo, load_sources() if sources is None else sources)):
        return None
    pid = patch if patch is not None else patch_id(diff)
    records = [(sha, r) for sha, r in decisions(repo, pr) if sha == head or (pid and pid in (r.get('patchId'), r.get('patch_id')))]
    rows = approvals.answered() if answers is None else answers
    by_id = {row['id']: row for row in rows or []}
    merges = []  # (who answered, where it is recorded)
    for sha, record in records:
        if record.get('pick') == MERGE:
            row = by_id.get(record.get('approval'))
            merges.append((row['by'] if row else record.get('by'), f'ledger decision at {sha[:12]}'))
    patched = {sha for sha, r in decisions(repo, pr) if pid and pid in (r.get('patchId'), r.get('patch_id'))}
    for row in rows or []:
        if approvals.is_merge(row) and approvals.about(row, repo, pr):
            named = approvals.shas(row)
            if any(head.startswith(sha) or any(full.startswith(sha) for full in patched) for sha in named):
                merges.append((row['by'], f'card {row.get("qn") or row["id"]}'))
    if any(who == approvals.PERSON for who, _ in merges):
        return None
    if merges:
        said = '; '.join(
            f'the Merge was answered by {who}, not by the person ({where})'
            if who
            else f'the Merge is there, but who answered was not recorded ({where})'
            for who, where in merges
        )
        return (
            f"{repo}#{pr} at {head[:12]} cannot merge: {said}. Only the person's own Merge on the PR's card merges it; ask them on it again"
        )
    others = [r.get('pick') for _, r in records if r.get('pick')]
    if others:
        return f'{repo}#{pr} at {head[:12]} was decided {others[-1]}, not Merge'
    return (
        f'{repo}#{pr} has no decision for head {head[:12]}: no Merge answer from the person for this head or its patch-id. '
        'Its review page needs its own card, answered Merge by the person, first'
    )


# Output --------------------------------------------------------------------------------------------------------------------------


def summary(report):
    if report['exempt']:
        return f'{report["repo"]}: exempt ({report["why"]})'
    lines = [
        f'{report["repo"]}: {len(report["prs"])} open PRs, {len(report["breaches"])} breach{"es" if len(report["breaches"]) != 1 else ""}'
    ]
    for row in report['prs']:
        if row.get('draft'):
            lines.append(f'  #{row["number"]} draft: exempt')
            continue
        said = ', '.join(row['lacks']) if row['lacks'] else f'ok (page via {row["page"]["via"]}, card via {row["card"]["via"]})'
        lines.append(f'  #{row["number"]} {row["head"][:7]}: {said}')
    if report.get('card'):
        lines.append(f'  card: {report["card"]} (Session {report["session"] or "none"})')
    for sent in report['sent_back']:
        lines.append(f'  sent back #{sent["pr"]} to panel {sent["panel"]}')
    return '\n'.join(lines)


def html_report(reports, title):
    e = html.escape
    parts = []
    for report in reports:
        rows = ''.join(
            f'<tr><td><a href="{e(r["url"])}">#{r["number"]}</a> {e(r["title"])}</td><td>{e(r["head"][:7])}</td>'
            f'<td>{"draft, exempt" if r.get("draft") else e("; ".join(r["lacks"]) or "page and card in place")}</td></tr>'
            for r in report['prs']
        )
        head = f'{e(report["repo"])}' + (' (exempt)' if report['exempt'] else '')
        parts.append(f'<h2>{head}</h2><table><tr><th>PR</th><th>Head</th><th>What it lacks</th></tr>{rows}</table>')
    return f'<!doctype html><meta charset="utf-8"><title>{e(title)}</title><h1>{e(title)}</h1>{"".join(parts)}\n'
