"""Signal tickets (sf#830; carehub ADR-0020, the closed improvement loop of carehub#1238): the night watch files one GitHub issue per
production error, labelled night-watch and signal, with no step label. The dispatcher takes it as a settled bug (never grilled; the owner
is asked only at Merge), starts at most 3 signal builds per 24 hours per repository (Serious first, the rest wait unlabelled), leaves the
ticket open after the merge (only the loop closes it), starts one more fix when the loop says the error is still firing (or the night
watch reopens the ticket), and puts a second miss in front of the owner. The tracker is the truth: every count is read from comments."""
from __future__ import annotations

import datetime
import json
import re
import time
from dataclasses import dataclass, replace
from typing import Callable, Optional

from . import fmt, ledger

LABELS = ('night-watch', 'signal')
CAP = 3                                   # signal builds started per 24 hours per repository (owner, 7 Dec 2026, carehub#1238 Q6)
WINDOW_S = 24 * 3600
BUILD_MARK = '<!-- dispatch:signal-build -->'      # one comment per signal build started: the cap and the miss rule count these
DECIDED = 'ADR-0020 (owner, 7 Dec 2026): a signal ticket is a settled bug; the owner is asked only at Merge'
RANK = {'Serious': 0, 'Degraded': 1}
TIER = re.compile(r'^Tier: (\w+)', re.M)
# what the loop writes when the fix is live and the error still fires (carehub#1267), and what the night watch writes when it reopens a
# closed ticket (carehub services/night-watch/src/tickets.mjs, reopenSignalTicket): both mean the fix did not stop the error
MISS = re.compile(r'^\s*(still firing\b|the error came back after this ticket was closed)', re.I)
MISSED_TWICE = 'the fix missed twice; the error is still firing on production'     # signals.stop's reason, read back by misses()
PER_PR = ('pr', 'review-page', 'review-page-on', 'verified-patch', 'reviewed-patch', 'review-verdict', 'conflict-fix', 'ui-files', 'test-evidence',
          'design-check', 'bench', 'bench-head')       # one PR's facts: a new fix on the same ticket starts without them


def _names(labels) -> set:
    return {(l.get('name') if isinstance(l, dict) else l) for l in labels or ()}


def is_signal_ticket(task) -> bool:
    """A Task or a raw issue the night watch filed: both labels (carehub#1266's label contract)."""
    if isinstance(task, dict):
        return set(LABELS) <= _names(task.get('labels'))
    return bool(getattr(task, 'signal', False))


def queued(issue: dict) -> bool:
    """A signal ticket no tick has taken yet: both labels and no step label."""
    return is_signal_ticket(issue) and not any(n.startswith('step:') for n in _names(issue.get('labels')))


def tier(text: str) -> str:
    m = TIER.search(text or '')
    return m.group(1) if m and m.group(1) in RANK else 'Degraded'


def _when(comment: dict) -> float:
    """A comment's time. One with no readable time counts as now, so it never frees a place under the cap."""
    try:
        return datetime.datetime.strptime(comment['createdAt'], '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc).timestamp()
    except (KeyError, TypeError, ValueError):
        return time.time()


def signal_builds_today(repo: str, now: Optional[float] = None, gh: Callable = None) -> int:
    """Signal builds started in `repo` in the 24 hours before now, closed tickets included: one start comment each."""
    now = time.time() if now is None else now
    since = datetime.datetime.fromtimestamp(now - WINDOW_S, datetime.timezone.utc).strftime('%Y-%m-%d')
    got = json.loads((gh or ledger.gh)('issue', 'list', '-R', repo, '--state', 'all', '--label', 'signal', '--limit', '200',
                                       '--search', f'updated:>={since}', '--json', 'number,labels,comments') or '[]')
    return sum(1 for i in got if is_signal_ticket(i) for c in i.get('comments') or ()
               if (c.get('body') or '').startswith(BUILD_MARK) and now - _when(c) < WINDOW_S)


@dataclass(frozen=True)
class Misses:
    """What the comments say about a signal task after its merge."""
    builds: int         # signal builds started since the owner's last Send back on the second-miss page
    reset: bool         # the owner sent it back after a second miss: one more fix, then him again
    pending: bool       # a miss came after the newest build start, and nothing has answered it yet


def misses(comments) -> Misses:
    builds, reset, last_build, last_miss, stopped = 0, False, -1, -1, False
    for n, c in enumerate(comments):
        text = c.get('body') or ''
        if MISSED_TWICE in text and text.startswith('dispatch: stopped'):
            stopped = True
        elif text.strip() == ledger.RESET and stopped:
            # only the owner's Send back on the second-miss page; a rework-cap or spend-cap Send back during a fix resets nothing here
            builds, reset, stopped = 0, True, False
        elif text.startswith(BUILD_MARK):
            builds, last_build = builds + 1, n
        elif MISS.match(text):
            last_miss = n
    return Misses(builds, reset, last_miss > last_build)


def second_miss(m: Misses) -> bool:
    """The first fix and one more (carehub#1238 Q4); after the owner's Send back, one more."""
    return m.pending and m.builds >= (1 if m.reset else 2)


def wants_fix(m: Misses) -> bool:
    return m.pending and not second_miss(m)


def order(items) -> list:
    """Serious first, then the oldest ticket."""
    return sorted(items, key=lambda x: (RANK.get(x[0], 1), x[1]))


def mark_start(repo: str, number: int, n: int, what: str) -> None:
    ledger.gh('issue', 'comment', str(number), '-R', repo, '--body',
              f'{BUILD_MARK}\nSignal build started ({what}): {n} of {CAP} signal builds in {repo} in the last 24 hours (ADR-0020, Q6).')


def settle_signal(task) -> 'ledger.Task':
    """Like `file-change --settled`: the grill approved in ADR-0020's words, the prototype too (the owner is asked only at Merge), no
    screen guess for the model, and a state comment. The next step moves it to build; its implementor starts there."""
    task = ledger._approve(task, 'grill', DECIDED, 'the owner (ADR-0020)', None)
    task = ledger._approve(task, 'prototype', DECIDED, 'the owner (ADR-0020)', None)
    task = ledger.record_artifacts(task, {'ui-guess': 'no', 'ui-guess-why': 'a signal ticket: a settled bug, no prototype (ADR-0020)'})
    return ledger.write_state(task, 'grill', DECIDED, 'Filed by the night watch; settled at intake, never grilled',
                              'build: its implementor starts (/diagnosing-bugs, a failing test first, the PR says Refs #n)')


def retry(task, why: str, config) -> 'ledger.Task':
    """One more fix on the same ticket: the merged PR is kept as history, its facts cleared, and the task goes back to build. The
    owner's Merge was for the first fix, so its label goes: the new PR waits for his Merge again."""
    done = [p for p in str(task.artifacts.get('signal-prs') or '').split(',') if p] + ([str(task.artifacts['pr'])] if task.artifacts.get('pr') else [])
    task = ledger.record_artifacts(task, {**{k: None for k in PER_PR}, 'signal-prs': ','.join(done) or None})
    if 'merge' in task.approvals:
        ledger.gh('issue', 'edit', str(task.number), '-R', task.repo, '--remove-label', 'approved:merge')
    task = ledger.revert(task, 'build', why, config)
    return replace(task, approvals=task.approvals - {'merge'}, docs_only=False, head=None, patch=None, reviews=())


# ---- a merged fix that stalls before production (carehub#1238 Q5, carehub#1268, sf#898) --------------------------------------------
# The night watch labels the ticket release-stalled, comments on it ("Night watch: PR #12 merged 7 hours ago and is not on production. ...";
# carehub services/night-watch/src/releases.mjs, describe) and pushes to the owner itself; it takes the label off once a release with the
# fix runs on production. The dispatcher only shows the task stuck while the label is there: one line in Needs you and on its status.

STALLED_SAYS = 'Night watch:'
STALLED_DEFAULT = 'Night watch: its merged fix is not on production yet.'


def stalled_why(comments) -> str:
    """The first paragraph of the night watch's newest stall comment, on one line."""
    for c in reversed(list(comments or ())):
        text = (c.get('body') or '').strip()
        if text.startswith(STALLED_SAYS):
            return ' '.join(text.split('\n\n', 1)[0].split())
    return STALLED_DEFAULT


def stalled_line(task) -> dict:
    """The task's line on the waiting list, mirrored to its Needs-you item (needsyou.line); it links the issue, where the night watch's
    comments are. Ids and hashes in the night watch's words are scrubbed (ADR 0016)."""
    return {'key': f'{ledger.RELEASE_STALLED}:{task.id}', 'task': task.id, 'title': task.title, 'kind': 'stuck',
            'what': fmt.scrub(task.stalled or STALLED_DEFAULT), 'url': f'https://github.com/{task.repo}/issues/{task.number}'}


def stop(task, why: str) -> 'ledger.Task':
    """A second miss: needs:owner and one line on the issue; the tick puts his page up (bin/dispatch owner_asks)."""
    ledger.ensure_label(task.repo, ledger.STOPPED)
    ledger.gh('issue', 'edit', str(task.number), '-R', task.repo, '--add-label', ledger.STOPPED)
    ledger.gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', f'dispatch: stopped: {why}. Waiting for the owner.')
    return replace(task, stopped=True)
