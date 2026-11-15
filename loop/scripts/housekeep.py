#!/usr/bin/env python3
"""The loop's routine housekeeping, with no model and no owner (owner, 2026-11-07: "MORE PROACTIVE").

- Closes an open issue of any source repository (ticket-sources.json) that a merged PR of that repository names (`Closes #n`, `Fixes #n`, `Resolves #n`, `Ticket: n`) while no open PR
  still names it. GitHub closes it only for `Closes` into the default branch, so a stacked PR's or a trailer-named ticket stayed open.
- Settles a legacy ticket file a merged PR of its repository names by its file name or branch while no open PR does: it files the carrying issue
  `<title> (ticket <n>)` and closes it as completed, which is how a file counts as resolved (loop.py `with_issue_status`). No commit.
Worktrees are AO's: a session's worktree goes when AO ends the session, so nothing here removes one.
LOOP_DRY=1 reports what it would do and does nothing.

stdin:  {"state": {...}}
stdout: {"housekept": str}   (JSON: {"closed": [...], "settled": [...]})
"""
import json
import os
import re
import subprocess
from pathlib import Path

from loop import ROOT, SOURCES, every_ticket, finish, on_github, pull_requests, state

# A closing keyword, or a `Ticket: n` trailer line. Prose such as "until the cutover (ticket 553)" only names a ticket.
CLOSES = r'\b(?:[Cc]lose[sd]?|[Ff]ix(?:e[sd])?|[Rr]esolve[sd]?) #{n}\b|(?m:^[Tt]icket: *#?{n}\b)'


def issues_to_close(every, pulls):
    """Open issues a merged PR of their own repository names while no open PR does, each with the merged PR and its repository."""
    found = []
    for ticket in every:
        if ticket.get('source') != 'github':
            continue
        pattern = CLOSES.format(n=ticket['number'])
        # Another repository's PR naming the same number closes that repository's issue, never this one. An untagged PR is this checkout's.
        repo = ticket.get('repo')
        own = [p for p in pulls or [] if ('repo' in p and p['repo'] == repo) or ('repo' not in p and ticket.get('own'))]
        naming = [p for p in own if re.search(pattern, f"{p.get('title') or ''}\n{p.get('body') or ''}")]
        merged = [p['number'] for p in naming if p['state'] == 'MERGED']
        if merged and not any(p['state'] == 'OPEN' for p in naming):
            found.append({'number': ticket['number'], 'pr': merged[0], 'repo': ticket.get('repo')})
    return found


def files_to_settle(every, pulls):
    """Open legacy ticket files that a merged PR of their repository names by file name or branch while no open PR does.
    A file of this checkout is relative; another repository's is absolute and only that repository's PRs count."""
    found = []
    for ticket in every:
        if ticket.get('source', 'file') != 'file' or ticket['status'] in ('resolved', 'done', 'closed', 'wontfix', 'superseded'):
            continue
        here = not Path(ticket['path']).is_absolute()
        stem = Path(ticket['path']).stem
        own = [p for p in pulls or [] if ('repo' in p and p['repo'] == ticket.get('repo')) or ('repo' not in p and here)]
        naming = [p for p in own if stem in ' '.join(str(p.get(k) or '') for k in ('title', 'body', 'headRefName'))]
        merged = [p['number'] for p in naming if p['state'] == 'MERGED']
        if merged and not any(p['state'] == 'OPEN' for p in naming):
            found.append({'number': ticket['number'], 'title': ticket['title'], 'path': ticket['path'], 'pr': merged[0], 'repo': ticket.get('repo')})
    return found


def repo_args(sources, repo):
    """`--repo OWNER/NAME` for a source on GitHub elsewhere; nothing for this checkout's own repository, which gh reads from the remote."""
    where = on_github(sources.get(repo, {})) or ('{owner}', '{repo}')
    return [] if where[0].startswith('{') else ['--repo', '/'.join(where)]


if __name__ == '__main__':
    state()
    dry = bool(os.environ.get('LOOP_DRY'))
    every, pulls = every_ticket(), pull_requests()
    closing = issues_to_close(every, pulls)
    settling = files_to_settle(every, pulls)
    closed, settled = [], []
    sources = json.loads(SOURCES.read_text())
    if not dry:
        for issue in closing:
            repo = repo_args(sources, issue['repo'])
            done = subprocess.run(['gh', 'issue', 'close', str(issue['number']), *repo, '--reason', 'completed', '--comment',
                                   f"Closed by the ticket loop: PR #{issue['pr']} merged and closes it.\n\n---\n_Posted by the ticket loop (software-factory loop/)_"],
                                  cwd=ROOT, text=True, capture_output=True)
            if done.returncode == 0:
                closed.append(f"{issue['repo']}#{issue['number']}")
        for ticket in settling:
            repo = repo_args(sources, ticket['repo'])
            made = subprocess.run(['gh', 'issue', 'create', *repo, '--title', f"{ticket['title']} (ticket {ticket['number']})", '--body',
                                   f"Carries `{ticket['path']}`. Done by merged PR #{ticket['pr']}, which names it.\n\n---\n_Posted by the ticket loop (software-factory loop/)_"],
                                  cwd=ROOT, text=True, capture_output=True)
            if made.returncode == 0 and subprocess.run(['gh', 'issue', 'close', made.stdout.strip(), '--reason', 'completed'], cwd=ROOT,
                                                       capture_output=True).returncode == 0:
                settled.append(ticket['number'])
    finish(housekept=json.dumps({'closed': closed, 'settled': settled, 'dry': dry, 'would_close': [f"{i['repo']}#{i['number']}" for i in closing],
                                 'would_settle': [t['path'] for t in settling]}))
