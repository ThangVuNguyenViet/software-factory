"""The backlog page (ADR 0046, owner 9 Dec 2026: "agree"): the first pass of the minute check puts everything that waits on the owner
on one page, grouped by repo, each row with what is asked and the recommended answer. It is a list of links, never a decision of its
own (owner, 10 Dec 2026: one grill-with-ui page style and the one review page only): a page row opens its page, where he answers; a PR
row is a PR with no review page yet, linked to the PR, and its merge waits for its review page. Served by the one page server at
/backlog/. Plain code, no model call."""
from __future__ import annotations

import html
import json

DOCS = ('.md',)
DOC_DIRS = ('docs/', 'plans/')


def recommend(pr: dict) -> tuple:
    """(answer, why) for one open PR from its checks: green or none -> Merge; red -> Send back; running -> Wait."""
    checks = pr.get('statusCheckRollup') or []
    red = [c.get('name') or c.get('context') for c in checks if (c.get('conclusion') or c.get('state') or '').upper() in ('FAILURE', 'ERROR')]
    running = [c for c in checks if (c.get('status') or '').upper() in ('QUEUED', 'IN_PROGRESS', 'PENDING')]
    files = [f['path'] for f in pr.get('files') or []]
    docs = bool(files) and all(f.endswith(DOCS) or f.startswith(DOC_DIRS) for f in files)
    if red:
        return 'Send back', f'red: {", ".join(red[:3])}'
    if running:
        return 'Wait', 'checks still running'
    return 'Merge', 'docs only' if docs else ('checks green' if checks else 'no CI ran on it')


def rows(pages: list, prs_by_repo: dict, task_prs: set) -> dict:
    """{repo: [row]}: every waiting page, and every open non-draft PR that has no page of its own (task_prs: 'owner/repo#n' of PRs a
    task's review page already shows)."""
    out = {}
    for p in pages:
        repo = _repo(p.get('task') or p['url'])
        out.setdefault(repo, []).append({'kind': 'page', 'title': p['title'], 'question': p['line'], 'url': p['url'], 'answer': 'Open the page'})
    for repo, prs in sorted(prs_by_repo.items()):
        for pr in prs:
            if pr.get('isDraft') or f'{repo}#{pr["number"]}' in task_prs:
                continue
            answer, why = recommend(pr)
            out.setdefault(repo, []).append({'kind': 'pr', 'title': pr['title'], 'question': f'Merge PR #{pr["number"]}?', 'answer': answer,
                                             'why': why, 'repo': repo, 'pr': pr['number'], 'head': pr['headRefOid'], 'url': pr.get('url', '')})
    return out


def _repo(ref: str) -> str:
    if '#' in ref:
        return ref.split('#')[0]
    parts = ref.split('/w/', 1)[-1].split('/') if '/w/' in ref else []
    return '/'.join(parts[:2]) if len(parts) >= 2 else 'Questions'


def render(groups: dict, said: str = '') -> str:
    body = []
    for repo, rs in sorted(groups.items()):
        lines = []
        for r in rs:
            if r['kind'] == 'page':
                act = f'<a class="btn" href="{html.escape(r["url"])}" target="_blank">Open the page</a>'
            else:
                act = f'<a class="btn" href="{html.escape(r["url"])}" target="_blank">Open the PR</a>'
            why = f' <span class="why">({html.escape(r["why"])})</span>' if r.get('why') else ''
            lines.append(f'<tr><td>{html.escape(r["title"][:110])}</td><td>{html.escape(r["question"][:160])}</td>'
                         f'<td><b>{html.escape(r["answer"])}</b>{why}</td><td>{act}</td></tr>')
        body.append(f'<h2>{html.escape(repo)} · {len(rs)}</h2><table>{"".join(lines)}</table>')
    note = f'<p class="said">{html.escape(said)}</p>' if said else ''
    return ('<!doctype html><meta charset="utf-8"><title>Everything waiting on you</title><style>body{font:15px system-ui;max-width:1200px;'
            'margin:24px auto;padding:0 16px}table{width:100%;border-collapse:collapse}td{border-top:1px solid #8884;padding:8px;vertical-align:top}'
            '.why{opacity:.7}.said{font-weight:600}</style><h1>Everything waiting on you</h1>'
            + note + (''.join(body) or '<p>Nothing waits on you.</p>'))


# ---- the facts ---------------------------------------------------------------------------------------------------------------------

def open_prs(repos, gh) -> dict:
    out = {}
    for repo in repos:
        try:
            out[repo] = json.loads(gh('pr', 'list', '-R', repo, '--state', 'open', '--limit', '100', '--json',
                                      'number,title,isDraft,headRefOid,statusCheckRollup,files,url') or '[]')
        except Exception:   # noqa: BLE001 -- a repo GitHub cannot answer for is left off this time
            continue
    return out


def page(state, repos, said: str = '') -> str:
    from . import ledger, minute
    task_prs = {r[3:] for refs in minute.task_refs(state).values() for r in refs if r.startswith('pr:')}
    return render(rows(minute.pages(state), open_prs(repos, ledger.gh), task_prs), said)
