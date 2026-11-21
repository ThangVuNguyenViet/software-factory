"""Plain one-shot GitHub REST reads through the owner's `gh api` (sf#343): no cache, no quota floor, no poller.

Pane's PR watch (`runpane pr watch`) carries the polling load now: it batches fingerprints, keeps a quota reserve and sends events.
What is left here is the few reads a single event makes (a loop run, a merge reaction, one Merge click), each asked once, over
REST: the GraphQL quota ran out on 2026-11-12 and stopped every run. SF_GH replaces the gh binary (MERGE_BUTTON_GH, its old name). Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
import subprocess

GH = os.environ.get('SF_GH') or os.environ.get('MERGE_BUTTON_GH') or 'gh'  # MERGE_BUTTON_GH: the old name, still read
TIMEOUT = 60  # seconds; a hung gh must not hold a merge or a loop run


def parse_response(raw):
    """(status, headers, body) of `gh api -i` output: an HTTP status line, headers, a blank line, the body."""
    head, _, body = raw.replace('\r\n', '\n').partition('\n\n')
    lines = head.split('\n')
    try:
        status = int(lines[0].split()[1])
    except (IndexError, ValueError):
        return 0, {}, raw
    headers = {}
    for line in lines[1:]:
        name, sep, value = line.partition(':')
        if sep:
            headers[name.strip().lower()] = value.strip()
    return status, headers, body


def request(path, method='GET', fields=(), cwd=None, run=subprocess.run):
    """One REST call: (status, headers, body text). status 0 when gh gave no HTTP answer (body is then its error)."""
    command = [GH, 'api', '-i', *([] if method == 'GET' else ['-X', method]), path, *[a for f in fields for a in ('-f', f)]]
    try:
        done = run(command, text=True, capture_output=True, check=False, timeout=TIMEOUT, **({'cwd': cwd} if cwd else {}))
    except (OSError, subprocess.TimeoutExpired) as failed:
        return 0, {}, str(failed)
    status, headers, body = parse_response(done.stdout or '')
    if not status:
        body = (done.stderr or done.stdout or 'no answer').strip()
    return status, headers, body


def get_json(path, cwd=None):
    """The JSON at a REST path. RuntimeError when GitHub did not answer 200."""
    status, _, body = request(path, cwd=cwd)
    if status != 200:
        raise RuntimeError(f'GitHub answered {status or "nothing"} for {path}: {body[-200:]}')
    return json.loads(body) if body.strip() else None


def _next_page(link):
    """The path of the rel="next" page in a Link header, relative to the API root, or None."""
    for part in (link or '').split(','):
        if 'rel="next"' in part:
            url = part.split(';')[0].strip().strip('<>')
            return url.split('://', 1)[-1].split('/', 1)[-1]
    return None


def get_all(path, max_pages=50, cwd=None):
    """Every item of the REST list at `path` (a single object is a list of one), following Link pages up to `max_pages`.
    RuntimeError when a page is not answered 200; ValueError when one is not JSON."""
    items, page, pages = [], path, 0
    while page and pages < max_pages:
        status, headers, body = request(page, cwd=cwd)
        if status != 200:
            raise RuntimeError(f'GitHub answered {status or "nothing"} for {page}: {body[-200:]}')
        value = json.loads(body)
        items += value if isinstance(value, list) else [value]
        page, pages = _next_page(headers.get('link')), pages + 1
    return items
