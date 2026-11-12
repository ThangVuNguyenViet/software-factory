"""The merge ledger: which commit each PR's review page showed, and each merge handled exactly once.

Two paths can learn of the same merge: the owner's local merge button (bin/merge-button) and GitHub's merge event (on_github.py). Each
merge is keyed (repo, pr, merged head sha) and claimed by an atomic exclusive create of one file. Whoever creates it handles the merge;
the other path finds the file and only appends an acknowledgement beside it, so nothing is closed, ended or reverted twice.

The page record (`reviewed/`) is written when a review page's merge link is made (bin/merge-button link), outside any worktree, so it
survives AO removing the worker's worktree after the merge.

Layout under SHIP_LEDGER_DIR (default ~/.dsh/state/ship-ledger):
  reviewed/<owner>__<name>#<pr>.json      {"sha": the commit the page showed, "page": ..., "at": ..., "history": [...]}
  merges/<owner>__<name>#<pr>@<sha>.json  the claim: {"source", "at", ...}, then the outcome once handled
  merges/<owner>__<name>#<pr>@<sha>.acks.jsonl   one line per later path that found the claim
  locks/<owner>__<name>#<pr>.lock         held while the merge button works on a PR, so two clicks never merge twice

Runs on macOS's /usr/bin/python3 (3.9).
"""

import json
import os
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

UTC = timezone.utc  # noqa: UP017 (3.9 has no datetime.UTC)


def root():
    return Path(os.environ.get('SHIP_LEDGER_DIR') or Path.home() / '.dsh/state/ship-ledger')


def now():
    return datetime.now(UTC).isoformat(timespec='seconds')


def slug(repo, pr):
    return f'{repo.replace("/", "__")}#{pr}'


def _write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'.{path.name}.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(data, indent=2) + '\n')
    os.replace(tmp, path)


def _read(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return None


def record_reviewed(repo, pr, sha, page=None, via=None):
    """Remembers that the review page of `repo#pr` shows `sha`; earlier pages stay in `history`."""
    path = root() / 'reviewed' / f'{slug(repo, pr)}.json'
    old = _read(path) or {}
    history = old.get('history', [])
    if old.get('sha') and old['sha'] != sha:
        history.append({k: old[k] for k in ('sha', 'page', 'via', 'at') if k in old})
    _write_atomic(path, {'sha': sha, 'page': page, 'via': via, 'at': now(), 'history': history})


def reviewed(repo, pr):
    """The commit the latest review page of `repo#pr` shows, or None."""
    return (_read(root() / 'reviewed' / f'{slug(repo, pr)}.json') or {}).get('sha')


def merge_path(repo, pr, sha):
    return root() / 'merges' / f'{slug(repo, pr)}@{sha}.json'


def claim(repo, pr, sha, source, **facts):
    """True when this call is the first to see the merge of `repo#pr` at head `sha` and so must handle it. Otherwise it appends an
    acknowledgement and returns False. The exclusive create is atomic, so two paths at once cannot both win."""
    path = merge_path(repo, pr, sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        with open(path.with_name(path.name[: -len('.json')] + '.acks.jsonl'), 'a') as acks:
            acks.write(json.dumps({'source': source, 'at': now(), **facts}) + '\n')
        return False
    with os.fdopen(fd, 'w') as out:
        out.write(json.dumps({'source': source, 'at': now(), **facts}, indent=2) + '\n')
    return True


def claimed(repo, pr, sha):
    """The claim of that merge (with its outcome once handled), or None."""
    return _read(merge_path(repo, pr, sha))


def acknowledgements(repo, pr, sha):
    path = merge_path(repo, pr, sha)
    try:
        lines = path.with_name(path.name[: -len('.json')] + '.acks.jsonl').read_text().splitlines()
    except OSError:
        return []
    return [json.loads(line) for line in lines if line.strip()]


def finish(repo, pr, sha, outcome):
    """Adds the outcome to the claim. Only the path that won the claim calls this."""
    path = merge_path(repo, pr, sha)
    _write_atomic(path, {**(_read(path) or {}), 'outcome': outcome, 'finished': now()})


def release(repo, pr, sha):
    """Gives up a claim whose handling failed part-way (a revert that could not be made), so a later event tries again."""
    merge_path(repo, pr, sha).unlink(missing_ok=True)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextmanager
def merging(repo, pr):
    """Holds the per-PR merge lock, or raises Busy when another live process holds it. A lock left by a dead process is taken over."""
    path = root() / 'locks' / f'{slug(repo, pr)}.lock'
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
            break
        except FileExistsError:
            held = _read(path) or {}
            if held.get('pid') and _alive(held['pid']) and held.get('pid') != os.getpid():
                raise Busy(f'PR {pr} is already being merged (since {held.get("at")})') from None
            path.unlink(missing_ok=True)
    else:
        raise Busy(f'PR {pr} is already being merged')
    with os.fdopen(fd, 'w') as out:
        out.write(json.dumps({'pid': os.getpid(), 'at': now()}))
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


class Busy(Exception):
    pass


def wait_for(check, timeout, every, clock=time.monotonic, sleep=time.sleep):
    """Calls `check` until it returns something other than None, or `timeout` seconds pass; returns the last value."""
    end = clock() + timeout
    while True:
        value = check()
        if value is not None or clock() >= end:
            return value
        sleep(every)
