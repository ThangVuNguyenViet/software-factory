"""Plain REST reads of GitHub through the owner's gh login (no cache, no quota floor, no GraphQL).

A loop run or a merge is one event, not a poll: Pane's `runpane pr watch` carries the polling, so each caller reads once with `gh api`.
Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
import subprocess

GH = os.environ.get('MERGE_BUTTON_GH', 'gh')
REQUEST_TIMEOUT = 60


def parse_response(raw):
    """(status, headers, body) of `gh api -i` output: an HTTP status line, headers, a blank line, the body."""
    head, _, body = raw.replace('\r\n', '\n').partition('\n\n')
    lines = head.split('\n')
    status = int(lines[0].split()[1]) if lines and lines[0].startswith('HTTP/') else 0
    headers = {}
    for line in lines[1:]:
        name, _, value = line.partition(':')
        headers[name.strip().lower()] = value.strip()
    return status, headers, body


def request(path, cwd=None, extra=()):
    """One GET: (status, headers, body). `cwd` is where gh expands a {owner}/{repo} placeholder from the checkout's remote."""
    command = [GH, 'api', '-i', *extra, path]
    try:
        done = subprocess.run(command, text=True, capture_output=True, check=False, timeout=REQUEST_TIMEOUT, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return 0, {}, str(failed)
    status, headers, body = parse_response(done.stdout or '')
    return status, headers, body if status else (done.stderr or done.stdout or 'no answer')


def _next_page(link):
    for part in (link or '').split(','):
        if 'rel="next"' in part:
            return part.split(';')[0].strip().strip('<>').split('://', 1)[-1].split('/', 1)[-1]
    return None


def get_all(path, max_pages=50, cwd=None):
    """Every item of the REST list at `path` (a single object is a list of one), following Link pages. RuntimeError when GitHub
    cannot be read: an empty answer would read as nothing to do."""
    items, page, pages = [], path, 0
    while page and pages < max_pages:
        status, headers, body = request(page, cwd=cwd)
        if not 200 <= status < 300:
            raise RuntimeError(f'GitHub answered {status or "nothing"} for {page}: {body[-200:]}')
        value = json.loads(body)
        items += value if isinstance(value, list) else [value]
        page, pages = _next_page(headers.get('link')), pages + 1
    return items


def get_json(path, cwd=None):
    """The JSON object at `path`; RuntimeError when GitHub cannot be read."""
    return get_all(path, max_pages=1, cwd=cwd)[0]


def pull_state(repo, pr):
    """The PR as the merge code needs it: url, state (OPEN, MERGED, CLOSED), isDraft, headRefName, headRefOid, baseRefName,
    mergeStateStatus (CLEAN, UNSTABLE, BLOCKED, DIRTY, BEHIND, UNKNOWN, DRAFT, HAS_HOOKS), mergeCommit. RuntimeError when unreadable."""
    pull = get_json(f'repos/{repo}/pulls/{pr}')
    merged = bool(pull.get('merged'))
    return {
        'url': pull['html_url'],
        'state': 'MERGED' if merged else pull['state'].upper(),
        'isDraft': bool(pull.get('draft')),
        'headRefName': pull['head']['ref'],
        'headRefOid': pull['head']['sha'],
        'baseRefName': pull['base']['ref'],
        'mergeStateStatus': (pull.get('mergeable_state') or 'unknown').upper(),
        'mergeCommit': pull.get('merge_commit_sha') if merged else None,
    }


def failed_required_checks(repo, pr):
    """The required checks of PR `pr` that failed, as one line each; [] when none did. Checks that never ran are not failures.
    `gh pr checks --required` exits 8 while checks are pending and 1 on a failure; its JSON lists them either way."""
    done = subprocess.run(
        [GH, 'pr', 'checks', str(pr), '--repo', repo, '--required', '--json', 'name,bucket,description'],
        text=True, capture_output=True, check=False, timeout=REQUEST_TIMEOUT,
    )
    try:
        rows = json.loads(done.stdout or '[]')
    except ValueError:
        raise RuntimeError(f'gh pr checks could not be read: {(done.stderr or done.stdout).strip()[-200:]}') from None
    return [f"{row['name']} ran and failed ({row.get('description') or 'failed'})" for row in rows if row.get('bucket') == 'fail']
