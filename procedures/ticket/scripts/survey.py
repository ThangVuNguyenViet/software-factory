"""The ticket run's first step: what else is in flight in the repository, through gh, git and runpane, for the run state and every
brief. A PR is the ticket's own when it closes the ticket. Pane being down never fails the survey; GitHub being unreadable does, since
the driver's refusal rule reads the open PRs."""

import json
import re
import subprocess
import sys
from pathlib import Path


def run(*argv, cwd=None):
    return subprocess.run(list(argv), cwd=cwd, check=False, capture_output=True, text=True)


def closes(pr, number):
    """Whether the PR closes the ticket: GitHub's closing references, or a `Closes #n` / `Closes <issue url>` line in its body."""
    if any(ref.get('number') == number for ref in pr.get('closingIssuesReferences') or []):
        return True
    pattern = rf'(?i)\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+\S*(?:#|/issues/){number}\b'
    return bool(re.search(pattern, pr.get('body') or ''))


def prs(repo, number):
    fields = 'number,title,headRefName,body,files,closingIssuesReferences'
    done = run('gh', 'pr', 'list', '--repo', repo, '--state', 'open', '--limit', '200', '--json', fields)
    if done.returncode != 0:
        sys.exit(f'survey: could not list the open PRs of {repo}: {done.stderr.strip()}')
    return [
        {
            'number': pr['number'],
            'title': pr.get('title', ''),
            'branch': pr.get('headRefName', ''),
            'files': [item['path'] for item in pr.get('files') or []],
            'own': closes(pr, number),
        }
        for pr in json.loads(done.stdout or '[]')
    ]


def main_checkout(checkout):
    branch = run('git', 'branch', '--show-current', cwd=checkout).stdout.strip()
    dirty = [line[3:] for line in run('git', 'status', '--porcelain', cwd=checkout).stdout.splitlines() if line.strip()]
    return {'path': str(Path(checkout).resolve()), 'branch': branch, 'dirty': dirty}


def worktrees(checkout):
    found, current = [], {}
    for line in run('git', 'worktree', 'list', '--porcelain', cwd=checkout).stdout.splitlines() + ['']:
        if not line.strip():
            if current:
                found.append(current)
            current = {}
            continue
        key, _, value = line.partition(' ')
        if key == 'worktree':
            current['path'] = value
        elif key == 'branch':
            current['branch'] = value.removeprefix('refs/heads/')
        elif key == 'HEAD':
            current['head'] = value[:12]
    return found


def panes():
    """Pane's panes, or the reason they could not be read: Pane down never fails a run."""
    try:
        done = run('runpane', 'panes', 'list', '--json')
    except FileNotFoundError:
        return {'unreachable': 'Pane unreachable: runpane is not on PATH', 'panes': []}
    try:
        # runpane prints one JSON object, then, on an error, plain lines for people.
        data = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
    except ValueError:
        data = None
    if done.returncode != 0 or not isinstance(data, (dict, list)) or (isinstance(data, dict) and data.get('ok') is False):
        message = ((data or {}).get('error') or {}).get('message') if isinstance(data, dict) else None
        return {'unreachable': f'Pane unreachable: {message or done.stderr.strip() or "runpane failed"}', 'panes': []}
    listed = listing(data)
    if listed is None:
        return {'unreachable': 'Pane answered in a shape the survey does not read; panes not listed', 'panes': []}
    keep = ('id', 'name', 'branch', 'worktree', 'path', 'repo', 'status')
    return {'panes': [{key: pane[key] for key in keep if key in pane} for pane in listed if isinstance(pane, dict)]}


def listing(data):
    """The panes in runpane's answer (a list, or an object holding one under panes, sessions or data), or None."""
    inner = [data.get(key) for key in ('panes', 'sessions', 'data')] if isinstance(data, dict) else []
    for value in (data, *inner):
        if isinstance(value, list):
            return value
        if isinstance(value, dict) and isinstance(value.get('panes') or value.get('sessions'), list):
            return value.get('panes') or value.get('sessions')
    return None


def main():
    state = json.load(sys.stdin)['state']
    repo, number, checkout = state['repo'], int(state['number']), state['checkout']
    issue = run('gh', 'issue', 'view', str(number), '--repo', repo, '--json', 'title,body,url,labels')
    if issue.returncode != 0:
        sys.exit(f'survey: could not read {repo}#{number}: {issue.stderr.strip()}')
    pane = panes()
    inflight = {
        'prs': prs(repo, number),
        'main': main_checkout(checkout),
        'worktrees': worktrees(checkout),
        'panes': pane['panes'],
    }
    if pane.get('unreachable'):
        inflight['pane_note'] = pane['unreachable']
    json.dump({'ticket': json.loads(issue.stdout), 'inflight': inflight}, sys.stdout)


if __name__ == '__main__':
    main()
