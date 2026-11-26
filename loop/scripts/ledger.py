"""The merge ledger: which commit each PR's review page showed, and each merge handled exactly once.

Two paths can learn of the same merge: the owner's local merge button (bin/ship merge-button) and GitHub's merge event (on_github.py). Each
merge is keyed (repo, pr, merged head sha) and claimed by an atomic exclusive create of one file. Whoever creates it handles the merge;
the other path finds the file and only appends an acknowledgement beside it, so nothing is closed, ended or noted twice.

The page record (`reviewed/`) is written when a review page's merge link is made (bin/ship merge-button link), outside any worktree, so it
survives the harness removing the worker's worktree after the merge.

Layout under SHIP_LEDGER_DIR (default ~/.dsh/state/ship-ledger):
  reviewed/<owner>__<name>#<pr>.json      {"sha": the commit the page showed, "page": ..., "at": ..., "history": [...]}
  decisions/<owner>__<name>#<pr>@<sha>.json  the answer on that head's own card: {"pick": Merge|Send back|Hold, "page", "via",
                                          "note", "by", "at", "approval"?, "patchId"?}; every merge path refuses a head with no Merge
                                          by the person here or in Pane's approvals (fix 8, sf#412: pane/open_prs.py merge_refusal)
  merges/<owner>__<name>#<pr>@<sha>.json  the claim: {"source", "at", ...}, then the outcome once handled
  merges/<owner>__<name>#<pr>@<sha>.acks.jsonl   one line per later path that found the claim
  locks/<owner>__<name>#<pr>.lock         held while the merge button works on a PR, so two clicks never merge twice
  receipts/<owner>__<name>#<pr>@<sha>.json  the local review receipt libexec/ship-local writes for that exact head (below)
  resolving/<owner>__<name>#<pr>@<sha>.json one quick agent per conflict of that reviewed head with its base: who, which files, the outcome
  notes.jsonl                             what a ship or merge script has to say about a PR, one JSON line each (below)

No script posts a PR or issue comment (owner, 2026-11-17: "I'm the solo dev, only me here").
What a comment used to say is printed by the run and appended to notes.jsonl ({at, repo, pr, kind, head, text}; text null clears the
kind's note for that PR). Nothing lists them any more: the owner's list is Pane's to-dos (sf#344), and a note is read from this file.

The local review receipt (schema ship-local-receipt/1, agreed with software-factory-35 on 2026-11-12) is what the Merge button merges on,
instead of GitHub CI: {schema, repo, pr, head, base, page, pageSha256, merge, gate: {state, position, commit, steps}, session, reported,
at, sig}. `sig` is HMAC-SHA256 over the canonical JSON of the rest (Python's json.dumps with sort_keys and no spaces), keyed with the trimmed
text of this Mac's page key (SHIP_PAGE_KEY, default ~/.dsh/state/ship-page.key, the key ship/stamp.mjs signs pages with).

Runs on macOS's /usr/bin/python3 (3.9).
"""

import hashlib
import hmac
import json
import os
import re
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


def decision_path(repo, pr, sha):
    return root() / 'decisions' / f'{slug(repo, pr)}@{sha}.json'


def record_decision(repo, pr, sha, pick, page=None, via=None, note='', by=None, approval=None, patch_id=None):
    """The answer on the PR's own card (Merge, Send back or Hold) for the exact head its page showed (fix 8, owner 2026-11-26: baron
    #96-#98 merged with no page or card). A later head has no decision until its own page gets its own card. `by` is who answered
    ('you' for the person, 'autopilot', ...; None when the step could not tell), `approval` the Pane card's id and `patch_id` the
    change's patch-id: pane/open_prs.py `merge_refusal` merges only on the person's Merge (sf#412)."""
    if not re.fullmatch(r'[0-9a-f]{40}', sha or ''):
        raise ValueError(f'a decision is for a full head sha, not {sha!r}')
    record = {'pick': pick, 'page': page, 'via': via, 'note': note, 'by': by, 'at': now()}
    record.update({k: v for k, v in (('approval', approval), ('patchId', patch_id)) if v})
    _write_atomic(decision_path(repo, pr, sha), record)


def decision(repo, pr, sha):
    """The decision recorded for `repo#pr` at head `sha` ({pick, page, via, note, by, at, approval?, patchId?}), or None."""
    return _read(decision_path(repo, pr, sha)) if sha else None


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


def loop_ran_path(repo, pr):
    return root() / 'loop-ran' / f'{slug(repo, pr)}.json'


def loop_ran(repo, pr):
    """The record that the ticket loop already ran for the merge of `repo#pr` (on_github.py), or None (sf#165)."""
    return _read(loop_ran_path(repo, pr))


def record_loop_ran(repo, pr, **facts):
    """Notes that the loop ran for this merge, so a second merge event (a Pane's pr.merged reaction after the ship command fired it) only
    acknowledges it instead of running the loop twice."""
    _write_atomic(loop_ran_path(repo, pr), {'at': now(), **facts})


def notes_path():
    return root() / 'notes.jsonl'


def add_note(repo, pr, kind, text, head=None, merged=False):
    """Appends one note about `repo#pr` from the script `kind` (merge-button, ship-merge); text None clears that kind's note.
    `merged` marks the note a merge wrote."""
    path = notes_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    line = {'at': now(), 'repo': repo, 'pr': int(pr), 'kind': kind, 'head': head, 'text': text, **({'merged': True} if merged else {})}
    with path.open('a') as out:
        out.write(json.dumps(line) + '\n')
    return line


NOTE_DAYS = 14


def notes(days=NOTE_DAYS, at=None):
    """The latest note per (repo, pr, kind) from the last `days` days, oldest first, without cleared ones."""
    try:
        lines = notes_path().read_text().splitlines()
    except OSError:
        return []
    latest = {}
    for raw in lines:
        try:
            note = json.loads(raw)
            latest[(note['repo'], int(note['pr']), note['kind'])] = note
        except (ValueError, KeyError, TypeError):
            continue
    cutoff = (at or datetime.now(UTC)).timestamp() - days * 86400
    kept = []
    for (repo, pr, kind), note in latest.items():
        try:
            when = datetime.fromisoformat(note['at']).timestamp()
        except (ValueError, KeyError, TypeError):
            continue
        if note.get('text') and when >= cutoff:
            kept.append(note)
    return sorted(kept, key=lambda note: note['at'])


RECEIPT_SCHEMA = 'ship-local-receipt/1'
HEX40 = re.compile(r'[0-9a-f]{40}')


def receipt_path(repo, pr, sha):
    return root() / 'receipts' / f'{slug(repo, pr)}@{sha}.json'


def page_key():
    """This Mac's page key (the one ship/stamp.mjs signs with), or None when there is none."""
    path = Path(os.environ.get('SHIP_PAGE_KEY') or Path.home() / '.dsh/state/ship-page.key')
    try:
        return path.read_text().strip() or None
    except OSError:
        return None


def receipt_sig(key, receipt):
    body = {k: v for k, v in receipt.items() if k != 'sig'}
    canonical = json.dumps(body, sort_keys=True, separators=(',', ':')).encode()  # as libexec/ship-local signs: non-ASCII as \uXXXX
    return hmac.new(key.encode(), canonical, hashlib.sha256).hexdigest()


def receipt(repo, pr, sha):
    """(receipt, None) when a valid local receipt says the gate passed on exactly `sha` of `repo#pr`, else (None, the plain reason)."""
    if not HEX40.fullmatch(sha or ''):
        return None, 'the link does not name a full 40-character commit'
    path = receipt_path(repo, pr, sha)
    found = _read(path)
    if found is None:
        return None, f'no local review receipt for {sha[:9]}: the gate result for this exact commit is not on this Mac'
    key = page_key()
    if not key:
        return None, 'this Mac has no page key, so the receipt cannot be checked'
    if not isinstance(found, dict) or not hmac.compare_digest(str(found.get('sig', '')), receipt_sig(key, found)):
        return None, f'the receipt for {sha[:9]} is not signed by this Mac (sig)'
    gate = found.get('gate') if isinstance(found.get('gate'), dict) else {}
    wrong = [
        (found.get('schema') == RECEIPT_SCHEMA, f'it is not a {RECEIPT_SCHEMA} receipt (schema)'),
        (found.get('repo') == repo, f'it is for {found.get("repo")}, not {repo} (repo)'),
        (str(found.get('pr')) == str(pr), f'it is for PR {found.get("pr")}, not {pr} (pr)'),
        (found.get('head') == sha, f'it is for {str(found.get("head"))[:9]}, not {sha[:9]} (head)'),
        (gate.get('state') == 'passed', f'the gate has not passed: it is {gate.get("state") or "missing"} (gate.state)'),
        (gate.get('commit') == sha, f'the gate ran on {str(gate.get("commit"))[:9]}, not {sha[:9]} (gate.commit)'),
    ]
    for ok, why in wrong:
        if not ok:
            return None, f'the receipt for {sha[:9]} does not allow a merge: {why}'
    try:
        page = Path(found.get('page') or '').read_bytes()
    except OSError:
        return None, f'the review page {found.get("page")} is gone (page)'
    if hashlib.sha256(page).hexdigest() != found.get('pageSha256'):
        return None, f'the review page {found.get("page")} changed after the receipt was written (pageSha256)'
    return found, None


def resolution_path(repo, pr, sha):
    return root() / 'resolving' / f'{slug(repo, pr)}@{sha}.json'


def start_resolution(repo, pr, sha, **facts):
    """True when this call is the first for the conflict of reviewed head `sha`, so it alone starts the quick agent."""
    path = resolution_path(repo, pr, sha)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    except FileExistsError:
        return False
    with os.fdopen(fd, 'w') as out:
        out.write(json.dumps({'at': now(), **facts}, indent=2) + '\n')
    return True


def resolution(repo, pr, sha):
    """The record of the conflict of reviewed head `sha`, or None."""
    return _read(resolution_path(repo, pr, sha))


def update_resolution(repo, pr, sha, **facts):
    path = resolution_path(repo, pr, sha)
    _write_atomic(path, {**(_read(path) or {}), **facts})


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
