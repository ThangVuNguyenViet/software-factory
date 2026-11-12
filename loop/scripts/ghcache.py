"""GitHub reads that many waiters share, so the factory stays inside the owner's API quota (owner, 2026-11-12).

Many sessions poll GitHub at once; on 2026-11-12 the GraphQL quota ran out and every loop run failed. Every read of a PR's state by the
merge button, the merge reaction and the sweep goes through `pull_state_or_raise()`:

- REST, not GraphQL: `GET /repos/{repo}/pulls/{n}` and `GET /repos/{repo}/commits/{sha}/status` + `/check-runs`.
- One answer per PR at a time: a cache file per (repo, PR) under SHIP_LEDGER_DIR/gh-cache holds the last answer, its ETags and its
  time. A caller that finds it younger than `max_age` uses it with no request. Concurrent callers take a per-repo lock, so a burst of N
  waiters makes one request and the rest read what it stored (the "one shared poller per repo").
- Conditional requests: the stored ETag goes out as If-None-Match; GitHub answers 304, which does not count against the rate limit.
- Rate floor: every response's X-RateLimit-Remaining and X-RateLimit-Reset are kept per repo. Below `RATE_FLOOR` nothing is asked
  until the reset; callers get the cached answer marked stale, or `RateLimited` when there is none.
- Exponential backoff with jitter on 403/429 and 5xx, honouring Retry-After.

Requests go through `gh api -i`, so the owner's login is used and the headers are visible. Runs on macOS's /usr/bin/python3 (3.9).
"""

import fcntl
import hashlib
import json
import os
import random
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import ci_state

GH = os.environ.get('MERGE_BUTTON_GH', 'gh')
RATE_FLOOR = int(os.environ.get('GH_RATE_FLOOR', '500'))
MAX_TRIES = 4
REQUEST_TIMEOUT = 30  # seconds; a hung gh once held the repo lock for 26 minutes (2026-11-12)


class RateLimited(Exception):
    """The quota is below the floor (or exhausted) and no cached answer exists. Carries when it resets."""

    def __init__(self, reset_at):
        super().__init__(f'GitHub API quota is below {RATE_FLOOR}; it resets at {time.strftime("%H:%M:%S", time.localtime(reset_at))}')
        self.reset_at = reset_at


def _root():
    return Path(os.environ.get('SHIP_LEDGER_DIR') or Path.home() / '.dsh/state/ship-ledger') / 'gh-cache'


def _slug(repo):
    return repo.replace('/', '__')


def _read(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data))
    os.replace(tmp, path)


@contextmanager
def _repo_lock(repo):
    path = _root() / f'{_slug(repo)}.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w') as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(held, fcntl.LOCK_UN)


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


def request(path, etag=None, run=None, sleep=None, cwd=None):
    """One GET with backoff. Returns (status, headers, body); 304 means the ETag still matches. `cwd` is where gh expands a
    {owner}/{repo} placeholder in `path` from the checkout's remote."""
    run, sleep = run or subprocess.run, sleep or time.sleep
    for attempt in range(MAX_TRIES):
        command = [GH, 'api', '-i', path, *(['-H', f'If-None-Match: {etag}'] if etag else [])]
        try:
            done = run(command, text=True, capture_output=True, check=False, timeout=REQUEST_TIMEOUT, **({'cwd': cwd} if cwd else {}))
        except subprocess.TimeoutExpired:
            done = subprocess.CompletedProcess(command, 1, '', f'gh api timed out after {REQUEST_TIMEOUT}s')  # retried like a 5xx
        status, headers, body = parse_response(done.stdout or '')
        if status == 304 or 200 <= status < 300:
            return status, headers, body
        if status == 0 and done.returncode and 'HTTP 304' in (done.stderr or ''):
            return 304, headers, ''
        if status in (403, 429) and headers.get('x-ratelimit-remaining') == '0':
            return status, headers, body
        if status in (403, 429, 500, 502, 503, 504) or status == 0:
            wait = float(headers.get('retry-after') or 0) or min(60, 2**attempt + random.random())
            sleep(wait)
            continue
        return status, headers, body
    return status, headers, body


def _note_rate(repo, headers):
    if 'x-ratelimit-remaining' in headers:
        _write(
            _root() / f'{_slug(repo)}.rate.json',
            {'remaining': int(headers['x-ratelimit-remaining']), 'reset': int(headers.get('x-ratelimit-reset') or 0)},
        )


def rate(repo):
    """The last seen (remaining, reset) for `repo`'s account, or None."""
    seen = _read(_root() / f'{_slug(repo)}.rate.json')
    return (seen['remaining'], seen['reset']) if seen else None


def _below_floor(repo, now):
    seen = rate(repo)
    return seen if seen and seen[0] < RATE_FLOOR and now < seen[1] else None


def _get(repo, cache, key, path, now):
    """The JSON at `path`, revalidated with its stored ETag. Updates `cache[key]`."""
    stored = cache.get(key) or {}
    status, headers, body = request(path, stored.get('etag'))
    _note_rate(repo, headers)
    if status == 304 and 'body' in stored:
        return stored['body']
    if 200 <= status < 300:
        value = json.loads(body)
        cache[key] = {'etag': headers.get('etag'), 'body': value}
        return value
    if headers.get('x-ratelimit-remaining') == '0':
        raise RateLimited(int(headers.get('x-ratelimit-reset') or now + 60))
    raise RuntimeError(f'GitHub answered {status} for {path}: {body[-200:]}')


def get_json(repo, path, max_age=15, now=time.time):
    """Any REST GET under `repo` through the same cache, lock, ETags and quota floor: (body, fetched_at, stale). `fetched_at` is when
    GitHub last answered (200 or 304); `stale` is True when the floor kept it from being asked again."""
    cache_path = _root() / f'{_slug(repo)}~{hashlib.sha1(path.encode()).hexdigest()[:16]}.json'
    with _repo_lock(repo):
        cache = _read(cache_path, {})
        if 'body' in cache.get('get', {}) and now() - cache.get('at', 0) < max_age:
            return cache['get']['body'], cache['at'], False
        floor = _below_floor(repo, now())
        if floor:
            if 'body' in cache.get('get', {}):
                return cache['get']['body'], cache.get('at', 0), True
            raise RateLimited(floor[1])
        body = _get(repo, cache, 'get', path, now())
        cache['at'] = now()
        _write(cache_path, cache)
        return body, cache['at'], False


def pull_state_or_raise(repo, pr, max_age=15, now=time.time):
    """The PR as the merge code needs it: url, state (OPEN, MERGED, CLOSED), isDraft, headRefName, headRefOid, baseRefName,
    mergeStateStatus (CLEAN, UNSTABLE, BLOCKED, DIRTY, BEHIND, UNKNOWN, DRAFT, HAS_HOOKS), mergeCommit,
    ci (SUCCESS, PENDING, FAILURE, NOT_RUN or NONE; a job GitHub never started is NOT_RUN), `fetchedAt` (when GitHub last
    answered) and `stale` (True when the quota floor kept it from being asked again)."""
    cache_path = _root() / f'{_slug(repo)}#{pr}.json'
    with _repo_lock(repo):
        cache = _read(cache_path, {})
        if cache.get('answer') and now() - cache.get('at', 0) < max_age:
            return {**cache['answer'], 'fetchedAt': cache.get('at', 0)}
        floor = _below_floor(repo, now())
        if floor:
            if cache.get('answer'):
                return {**cache['answer'], 'fetchedAt': cache.get('at', 0), 'stale': True}
            raise RateLimited(floor[1])
        pull = _get(repo, cache, 'pull', f'repos/{repo}/pulls/{pr}', now())
        head = pull['head']['sha']
        status = _get(repo, cache, f'status:{head}', f'repos/{repo}/commits/{head}/status', now())
        runs = _get(repo, cache, f'checks:{head}', f'repos/{repo}/commits/{head}/check-runs?per_page=100', now())
        # A failed Actions run with no output of its own: only its annotations say whether GitHub refused to start it (billing).
        notes = {
            run['id']: _get(repo, cache, f'checks:notes:{run["id"]}:{head}', f'repos/{repo}/check-runs/{run["id"]}/annotations', now())
            for run in (runs or {}).get('check_runs', [])
            if run.get('id') and ci_state.needs_evidence(run)
        }
        answer = {
            'url': pull['html_url'],
            'state': 'MERGED' if pull.get('merged') else pull['state'].upper(),
            'isDraft': pull.get('draft', False),
            'headRefName': pull['head']['ref'],
            'headRefOid': head,
            'baseRefName': pull['base']['ref'],
            'mergeStateStatus': (pull.get('mergeable_state') or 'unknown').upper(),
            'mergeable': pull.get('mergeable'),
            'mergeCommit': {'oid': pull['merge_commit_sha']} if pull.get('merged') else None,
            'ci': ci_summary(status, runs, notes),
            'stale': False,
        }
        for key in [k for k in cache if k.startswith(('status:', 'checks:')) and not k.endswith(head)]:
            del cache[key]  # older heads' answers are no use
        cache['answer'], cache['at'] = answer, now()
        _write(cache_path, cache)
        return {**answer, 'fetchedAt': cache['at']}


def ci_summary(status, runs, notes=None):
    """SUCCESS, PENDING, FAILURE, NOT_RUN or NONE for one commit, from its combined status, its check runs and, for a failed Actions
    run with no output, its annotations (`notes`, by run id). A job GitHub never started (billing, no runner) is NOT_RUN, never
    FAILURE: hosted CI is optional and the local gate is the truth (loop/scripts/ci_state.py)."""
    states = [ci_state.status_state(s)[0] for s in (status or {}).get('statuses', [])]
    states += [ci_state.check_state(run, (notes or {}).get(run.get('id')))[0] for run in (runs or {}).get('check_runs', [])]
    return ci_state.summary(states)


def _next_page(link):
    """The path of the rel="next" page in a Link header, relative to the API root, or None."""
    for part in (link or '').split(','):
        if 'rel="next"' in part:
            url = part.split(';')[0].strip().strip('<>')
            return url.split('://', 1)[-1].split('/', 1)[-1]
    return None


def get_all(repo, path, max_pages=50, cwd=None, max_age=None):
    """Every item of the REST list at `path` (a single object is a list of one), following Link pages, as (items, stale).

    Each page is asked again with its stored ETag, so an unchanged list costs no quota; list in created order (sort=created&
    direction=asc) so a new item changes only the last page. Below the quota floor the stored items come back with stale=True, or
    RateLimited when there are none. An answer younger than `max_age` seconds (GH_LIST_MAX_AGE, default 120) is used with no request
    at all: the loop reads the same lists several times per event. Shares the repo lock, rate record and backoff with
    pull_state_or_raise."""
    max_age = float(os.environ.get('GH_LIST_MAX_AGE', '120')) if max_age is None else max_age
    cache_path = _root() / f'{_slug(repo)}~{hashlib.sha1(path.encode()).hexdigest()[:16]}.json'
    with _repo_lock(repo):
        cache = _read(cache_path, {})
        if 'items' in cache and time.time() - cache.get('at', 0) < max_age:
            return cache['items'], False
        floor = _below_floor(repo, time.time())
        if floor:
            if 'items' in cache:
                return cache['items'], True
            raise RateLimited(floor[1])
        items, page, pages = [], path, 0
        while page and pages < max_pages:
            stored = (cache.get('pages') or {}).get(page) or {}
            status, headers, body = request(page, stored.get('etag'), cwd=cwd)
            _note_rate(repo, headers)
            if status == 304 and 'body' in stored:
                value, following = stored['body'], stored.get('next')
            elif 200 <= status < 300:
                value, following = json.loads(body), _next_page(headers.get('link'))
                cache.setdefault('pages', {})[page] = {'etag': headers.get('etag'), 'body': value, 'next': following}
            elif headers.get('x-ratelimit-remaining') == '0':
                raise RateLimited(int(headers.get('x-ratelimit-reset') or time.time() + 60))
            else:
                raise RuntimeError(f'GitHub answered {status} for {page}: {body[-200:]}')
            items += value if isinstance(value, list) else [value]
            page, pages = following, pages + 1
        cache['items'], cache['at'] = items, time.time()
        _write(cache_path, cache)
        return items, False
