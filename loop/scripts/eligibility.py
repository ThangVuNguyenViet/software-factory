"""Before the loop lists a ticket as startable, this sorts each candidate into Ready to start or Propose to close, with a reason.
The loop never closes a ticket: closing is the owner's reply (`close <n>`, run_loop.py --close) or the merge of a PR that marks it.

Deterministic checks come first, each in its own function. What they leave undecided is the one judgement. The loop starts no hidden model call (owner, 2026-12-02: model work runs as a
visible Orca worker): `ask_model` pauses the ticket into eligibility-pending.json, dispatch.json carries one `eligibility` task for the
Orca worker (assets/eligibility.md), and the worker answers with `eligibility.py --answer <key> <verdict>`, which caches the
answer. Until then the ticket is "not checked" and stays in Ready to start. Answers are cached by ticket and last update, and each event
pauses at most `model_calls` tickets. Only an explicit SF_ASK command (a test, or a model the owner chose) is ever run in place of the pause.

  python3 eligibility.py --pending                  what waits on the agent, as JSON
  python3 eligibility.py --answer <key> <verdict>   the agent's verdict: ready, done or obsolete
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from pathlib import Path

from loop import ROOT, label

LOOP = ROOT / 'plans/reports/loop'
CACHE = LOOP / 'eligibility-cache.json'
PENDING = LOOP / 'eligibility-pending.json'
ASK = os.environ.get('SF_ASK')  # no default: unset, every undecided ticket pauses for an Orca eligibility worker
DEFAULTS = {'close_after_days': 60, 'model_calls': 30, 'model_timeout': 90, 'model_retry_minutes': 60}
VERDICTS = {
    'ready': None,
    'done': 'reads the ticket text as work that is already built.',
    'obsolete': 'reads the ticket text as out of date or no longer wanted.',
}
# Fastino's GLiDE refuses a request whose text is long (80 words of a ticket with paths already failed; 60 passed), so the model reads a
# digest: title, evidence, then the start of the text, cut at DIGEST_WORDS words and DIGEST_CHARS characters.
DIGEST_WORDS = 50
DIGEST_CHARS = 360

SUPERSEDING = re.compile(r'(?i)\b(?:supersedes|replaces)\b(.*)')
HASH_REFERENCE = re.compile(r'(?:([\w.-]+))?#(\d+)\b')
FILE_REFERENCE = re.compile(r'(?i)\bticket(?: file)?\s+(\d+)\b')
OWN_STATUS = re.compile(r'(?im)^\s*status:\s*superseded\b')
BACKTICKED = re.compile(r'`([^`\s]+)`')
NOT_A_PATH = re.compile(r'[*<>{}$|()\[\]]|://|^[~/-]')
ENDS_LIKE_A_PATH = re.compile(r'/$|\.\w+$')
TRAILER = re.compile(r'(?im)^\s*Ticket:\s*#?(\d+)\b|\b(?:close[sd]?|fix(?:e[sd])?|resolve[sd]?)\s+#(\d+)\b')


# The ticket rule (owner 2026-11-26): an open issue labelled `ready-for-agent` with none of these, every blocker
# closed, no open PR and no worker running for it is workable, and a workable ticket is always queued or running.
WORKABLE_LABEL = 'ready-for-agent'
HOLD_LABELS = ('needs-info', 'needs-triage', 'needs-human', 'ready-for-human', 'parked',
               'wayfinder:map', 'wayfinder:grilling', 'wayfinder:research', 'wayfinder:prototype')  # fmt: skip


def workable(labels, open_state=True, open_blockers=(), open_pulls=(), running=False):
    """(True, 'workable') or (False, why not), checked in the order the owner listed the rule."""
    if not open_state:
        return False, 'closed'
    if WORKABLE_LABEL not in labels:
        return False, f'not labelled {WORKABLE_LABEL}'
    held = [name for name in HOLD_LABELS if name in labels]
    if held:
        return False, 'labelled ' + ', '.join(held)
    if open_blockers:
        return False, 'blocked by ' + ', '.join(f'#{n}' for n in open_blockers)
    if open_pulls:
        return False, 'open PR ' + ', '.join(f'#{n}' for n in open_pulls)
    if running:
        return False, 'running'
    return True, 'workable'


def settings(spec):
    return {**DEFAULTS, **(spec.get('eligibility') or {})}


def ticket_text(ticket):
    """The words of a ticket: an issue's body, or its file."""
    if ticket.get('source') == 'github':
        return ticket.get('body') or ''
    try:
        return Path(ticket['base'], ticket['path']).read_text(errors='replace')
    except OSError:
        return ''


def repo_roots(sources):
    """Where each source repository is checked out on this machine: this checkout for ours, the `checkout` path for another. A remote-only source has none."""
    return {repo: (Path(s['checkout']).expanduser() if 'checkout' in s else ROOT) for repo, s in sources.items() if 'checkout' in s or 'remote' not in s}


def merged_commits(root=ROOT):
    """Ticket numbers that commits on origin/main name, each with the newest such commit and how it names it: `closes` (Closes, Fixes or
    Resolves #n) or `trailer` (Ticket: n), and the commit messages for file stems. Empty when git cannot say, so a missing history proposes
    nothing."""
    run = subprocess.run(['git', '-C', str(root), 'log', 'origin/main', '--format=%h%x00%B%x01', '-n', '5000'], text=True, capture_output=True)
    return commit_names(run.stdout if run.returncode == 0 else '')


def commit_names(log):
    """merged_commits for `git log --format=%h%x00%B%x01` output, newest first."""
    named, messages = {}, []
    for entry in log.split('\x01') if log else []:
        sha, _, message = entry.strip().partition('\x00')
        messages.append(message)
        for match in TRAILER.finditer(message):
            number, how = (int(match.group(2)), 'closes') if match.group(2) else (int(match.group(1)), 'trailer')
            if number not in named or (how == 'closes' and named[number][1] == 'trailer'):
                named[number] = (sha, how)
    return named, '\n'.join(messages)


def own_commit(ticket, history):
    named, _ = history
    return named.get(ticket['number']) if ticket.get('source') == 'github' and ticket.get('own') else None


def check_merged(ticket, history):
    """A commit on main closes the issue by name (`Closes #n`), yet it is still open. A `Ticket:` trailer or a merged PR that only names
    it says some work landed, not all of it, so that is evidence for the model (merge_evidence), not a reason on its own."""
    found = own_commit(ticket, history)
    return [f'commit {found[0]} on main says it closes it'] if found and found[1] == 'closes' else []


def merge_evidence(ticket, history):
    """What landed for the ticket without closing it: merged PRs and commits on main that name it."""
    evidence = []
    if ticket.get('merged_pulls'):
        evidence.append('merged PR ' + ', '.join(str(n) for n in ticket['merged_pulls']) + ' names it')
    found = own_commit(ticket, history)
    if found and found[1] == 'trailer':
        evidence.append(f'commit {found[0]} on main carries its Ticket trailer')
    _, messages = history
    if ticket.get('source') != 'github' and not Path(ticket['path']).is_absolute() and Path(ticket['path']).stem in messages:
        evidence.append('a commit on main names the ticket file')
    return evidence


def digest(ticket, text, evidence):
    """The short text the decision model reads: title, what landed, then the first words of the ticket, markdown marks removed."""
    plain = ' '.join(re.sub(r'[#*`>|_\[\]]', ' ', text).split())
    head = f"{ticket['title']}." + (f" Already landed: {'; '.join(evidence)}." if evidence else '')
    words = plain.split()[:max(10, DIGEST_WORDS - len(head.split()))]
    return f"{head} Ticket: {' '.join(words)}"[:DIGEST_CHARS]


def supersede_claims(every):
    """Every line of every open ticket that says it supersedes or replaces something, with the ticket that says it. Read once per event."""
    return [(other, match.group(1)) for other in every for match in SUPERSEDING.finditer(ticket_text(other))]


def check_replaced(ticket, claims, text):
    """The ticket's own Status says superseded, or another open ticket of the same repository says it supersedes or replaces this one."""
    reasons = ['its Status says superseded'] if OWN_STATUS.search(text) else []
    is_issue = ticket.get('source') == 'github'
    for other, line in claims:
        if (other['repo'], other['number'], other.get('source')) == (ticket['repo'], ticket['number'], ticket.get('source')):
            continue
        if is_issue:
            named = any(int(number) == ticket['number'] and (repo or other['repo']) == ticket['repo'] for repo, number in HASH_REFERENCE.findall(line))
        else:
            named = other['repo'] == ticket['repo'] and any(int(number) == ticket['number'] for number in FILE_REFERENCE.findall(line))
        if named:
            reasons.append(f'{label(other)} says it supersedes this')
            break
    return reasons


def check_parked(ticket, patterns):
    """The title matches loop.yaml `autostart.park`: out of the POC's scope."""
    return ['it matches the parked list, work out of the POC scope (loop.yaml autostart.park)'] if any(re.search(p, ticket['title']) for p in patterns or []) else []


def named_paths(text):
    """Backticked paths in a ticket: with a slash, no placeholder or URL, ending in a file extension or a slash."""
    found = []
    for raw in BACKTICKED.findall(text):
        path = re.sub(r'(?::\d+(?:-\d+)?)?(?:#.*)?[.,;:]*$', '', raw)
        if '/' in path and not NOT_A_PATH.search(path) and ENDS_LIKE_A_PATH.search(path) and path not in found:
            found.append(path)
    return found[:20]


def was_deleted(root, path):
    run = subprocess.run(['git', '-C', str(root), 'log', '--diff-filter=D', '-1', '--format=%h', '--', path], text=True, capture_output=True)
    return run.returncode == 0 and bool(run.stdout.strip())


def check_paths(root, text, deleted=was_deleted):
    """Every path the ticket names that once existed is gone, and none it names is still there. A path that never existed is a file the ticket
    would add, so it counts neither way."""
    if root is None:
        return []
    paths = named_paths(text)
    if any(Path(root, path).exists() for path in paths):
        return []
    gone = [path for path in paths if deleted(root, path)]
    return [f"the paths it names were removed from the repository ({', '.join('`' + p + '`' for p in gone[:3])})"] if gone else []


def check_age(ticket, limit):
    """Not updated for longer than `close_after_days`. Age only, not a verdict."""
    days = ticket.get('ticket_days')
    return [f'it was not updated for {days} days (age only, not a verdict)'] if days is not None and days > limit else []


def rule_reasons(ticket, claims, history, config, patterns, roots, text, deleted=was_deleted):
    root = Path(ticket['base']) if ticket.get('source') != 'github' else roots.get(ticket['repo'])
    return (check_merged(ticket, history) + check_replaced(ticket, claims, text) + check_parked(ticket, patterns)
            + check_paths(root, text, deleted) + check_age(ticket, config['close_after_days']))


def cache_key(ticket, text):
    """A ticket's answer holds until the ticket or what it is asked with changes."""
    seen = hashlib.sha1(text.encode()).hexdigest()[:12]
    if ticket.get('source') == 'github':
        return f"{ticket['repo']}#{ticket['number']}@{ticket['updated_at']}/{seen}"
    return f"{ticket['repo']}:file:{ticket['number']}@{seen}"


def load_json(path):
    try:
        data = json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_json(data, path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(data, indent=2, sort_keys=True) + '\n')


def ask_model(ticket, text, timeout=DEFAULTS['model_timeout']):
    """With SF_ASK unset (the default) no model runs: returns (None, {'proposed': None}), a pause for the Orca eligibility worker.
    With SF_ASK set, one call of that command for the ticket's verdict: (verdict, None) when it answered one of VERDICTS, or
    (None, pause) when it answered anything else (`proposed` is its word if it was a verdict). (None, None) when the command is
    missing, failed or took too long. Nothing of the answer is printed."""
    if not ASK:
        return None, {'proposed': None}
    question = (
        'You sort tickets for a ticket loop. Answer with exactly one word: ready (the work is not built yet and nothing says it was '
        'replaced or dropped), done (the work is already built, merged or shipped) or obsolete (replaced, superseded, dropped or no '
        'longer wanted).\n\nTicket: ' + label(ticket) + '\n\n' + (text or '')[:4000]
    )
    command = [*shlex.split(ASK), question]
    try:
        run = subprocess.run(command, text=True, capture_output=True, timeout=timeout + 30)
    except (subprocess.TimeoutExpired, OSError):
        return None, None
    return read_answer(run.returncode, run.stdout)


def read_answer(code, out):
    """What the model said: (verdict, None) for a one-word verdict, (None, {'proposed'}) for any other answer, else (None, None)."""
    if code or not (out or '').strip():
        return None, None
    said = out.strip().lower().strip('.`*\'" \n')
    if said in VERDICTS:
        return said, None
    found = [word for word in VERDICTS if re.search(rf'\b{word}\b', said)]
    return None, {'proposed': found[0] if len(found) == 1 else None}


def answer(key, verdict, cache_path=CACHE, pending_path=PENDING):
    """The agent's verdict for a ticket waiting in eligibility-pending.json: resumes its paused run and caches the answer for the next event."""
    if verdict not in VERDICTS:
        raise SystemExit(f"eligibility: the verdict must be one of {', '.join(VERDICTS)}")
    pending = load_json(pending_path)
    if key not in pending:
        raise SystemExit(f'eligibility: nothing waits for {key}; see --pending')
    cache = load_json(cache_path)
    cache[key] = {'verdict': verdict, 'by': 'agent'}
    save_json(cache, cache_path)
    del pending[key]
    save_json(pending, pending_path)
    return {'key': key, 'verdict': verdict}


def eligibility(fresh, stale, every, running, spec, roots, history=None, ask=ask_model, cache=None, pending=None, now=None, deleted=was_deleted):
    """Sorts the candidates (`fresh` then `stale`) into those that stay (still ranked) and `to_close`, each ticket with its reasons.
    Returns (fresh, stale, to_close, not_checked); `not_checked` lists the tickets nobody answered for yet. Work already running is left alone.
    `ask(ticket, text)` is the decision model. A pause goes to `pending` for the agent; a failure stops further asking this event, and
    `model_retry_minutes` keeps later events from asking at once."""
    config = settings(spec)
    patterns = (spec.get('autostart') or {}).get('park')
    history = merged_commits(ROOT) if history is None else history
    cache = {} if cache is None else cache
    pending = {} if pending is None else pending
    claims = supersede_claims(every)
    now = time.time() if now is None else now
    calls, down = 0, now < cache.get('_unavailable_until', 0)
    to_close, not_checked, kept = [], [], {'fresh': [], 'stale': []}
    for group, tickets in (('fresh', fresh), ('stale', stale)):
        for ticket in tickets:
            text = ticket_text(ticket)
            bare = {k: v for k, v in ticket.items() if k not in ('body', 'updated_at')}
            if f"{ticket['repo']}#{ticket['number']}" in running:
                kept[group].append(bare)
                continue
            reasons = rule_reasons(ticket, claims, history, config, patterns, roots, text, deleted)
            if reasons:
                to_close.append({'ticket': bare, 'reason': 'Reasons: ' + '; '.join(reasons) + '.', 'checked_by': 'rules'})
                continue
            evidence = merge_evidence(ticket, history)
            asked = digest(ticket, text, evidence)
            key = cache_key(ticket, asked)
            verdict = (cache.get(key) or {}).get('verdict')
            if verdict is None and key not in pending and not down and calls < config['model_calls']:
                calls += 1
                verdict, pause = ask(ticket, asked)
                if verdict in VERDICTS:
                    cache[key] = {'verdict': verdict, 'by': 'model'}
                elif pause:
                    verdict = None
                    pending[key] = {'ticket': label(ticket), 'title': ticket['title'], 'url': ticket['path'], **pause}
                else:
                    verdict, down = None, True
                    cache['_unavailable_until'] = now + config['model_retry_minutes'] * 60
            if verdict is None:
                not_checked.append(label(ticket))
            if VERDICTS.get(verdict):
                by = (cache.get(key) or {}).get('by', 'model')
                landed = f" ({'; '.join(evidence)})" if evidence else ''
                to_close.append({'ticket': bare, 'checked_by': by, 'reason': f"{'The agent' if by == 'agent' else 'The decision model'} {VERDICTS[verdict][:-1]}{landed}."
                                 + (' It read a short digest of the ticket, so check it before closing.' if by == 'model' else '')})
            else:
                kept[group].append(bare)
    return kept['fresh'], kept['stale'], to_close, not_checked


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--pending', action='store_true')
    action.add_argument('--answer', nargs=2, metavar=('KEY', 'VERDICT'))
    args = parser.parse_args()
    print(json.dumps(load_json(PENDING) if args.pending else answer(*args.answer), indent=2))
