"""The one code review a PR head gets: AO's native reviewer, at most once per head (owner, 2026-11-12: tokens were spent too fast,
and the same review must not run twice). bin/ship's default path (libexec/ship-local) calls `decide` and then `start` for the receipt.

The rules, each with a test in tests/test_ship_one_review.py:
  1. once per head: a receipt for this head that already carries a review (started or with a verdict) makes no `ao review` call;
     AO's own list is read once and a run it already has for this head is taken as is, also with no new run;
  2. skip by allowlist: a change whose every file matches ship.json `review.skip` (default below: Markdown and other docs, lock
     files, generated files) gets no review, and the receipt says why;
  3. a new head is a new review: nothing is carried over from another head's receipt.
Effort is ship.json `review.effort`, `medium` unless the project says otherwise, passed as `ao review trigger --effort`.
No `--rerun`, ever: a second pass on the same head is the duplicate this module exists to prevent.

The receipt's `review` block (ship-local-receipt/1, an added key the Merge button ignores when it does not read it):
  {"state": "skipped" | "started" | "approved" | "changes_requested" | "running" | "failed",
   "head": <sha>, "run": <AO run id or null>, "effort": <level or null>, "reason": <why skipped or failed, or null>}
"""

import fnmatch
import json
import os
import shutil
import subprocess
from pathlib import Path

# What a change may consist of and still need no code review: nothing in it runs. A project replaces the list in ship.json.
DEFAULT_SKIP = (
    '*.md',
    '*.mdx',
    '*.txt',
    '*.rst',
    'docs/**',
    'LICENSE*',
    'NOTICE*',
    '*.lock',
    'package-lock.json',
    'pnpm-lock.yaml',
    'yarn.lock',
    'uv.lock',
    'poetry.lock',
    'Cargo.lock',
    'pubspec.lock',
    'go.sum',
    '*.g.dart',
    '*.freezed.dart',
    '*.mapper.dart',
    '*.generated.*',
    '*.snap',
    '*.svg',
)
DEFAULT_EFFORT = 'medium'
EFFORTS = ('minimal', 'low', 'medium', 'high', 'xhigh')
SETTINGS = ('skip', 'effort', 'context', 'project', 'build')
FINISHED = ('approved', 'changes_requested')


def sh(args, **kw):
    try:
        return subprocess.run(args, text=True, capture_output=True, check=False, **kw)
    except OSError as missing:  # no `ao` on this machine: an answer, never a crash of bin/ship
        return subprocess.CompletedProcess(args, 127, '', str(missing))


def settings(root='.'):
    """(skip patterns, effort) from ship.json's `review` block. A misspelt key or an unknown effort fails, as ship/config.mjs does."""
    path = Path(root) / 'ship.json'
    review = (json.loads(path.read_text()).get('review') or {}) if path.exists() else {}
    unknown = sorted(set(review) - set(SETTINGS))
    if unknown:
        raise SystemExit(f'ship: {path}: review.{unknown[0]} is not a ship setting; the settings are {", ".join(SETTINGS)}.')
    effort = review.get('effort', DEFAULT_EFFORT)
    if effort not in EFFORTS:
        raise SystemExit(f'ship: {path}: review.effort is {effort!r}; it is one of {", ".join(EFFORTS)}.')
    skip = review.get('skip', list(DEFAULT_SKIP))
    if not isinstance(skip, list) or not all(isinstance(item, str) for item in skip):
        raise SystemExit(f'ship: {path}: review.skip is a list of path patterns.')
    return skip, effort


def matches(name, pattern):
    """fnmatch on the whole path, and on the file name for a pattern without a slash; `dir/**` covers everything under dir."""
    if pattern.endswith('/**'):
        return name.startswith(pattern[:-2])
    return fnmatch.fnmatch(name, pattern) or ('/' not in pattern and fnmatch.fnmatch(name.rsplit('/', 1)[-1], pattern))


def changed_files(base):
    out = sh(['git', 'diff', '--name-only', f'{base}...HEAD'])
    return [line for line in out.stdout.splitlines() if line]


def skip_reason(files, patterns):
    """Why this change needs no review (every file on the allowlist), or None."""
    if not files:
        return None
    if all(any(matches(name, pattern) for pattern in patterns) for name in files):
        shown = ', '.join(files[:3]) + (f' and {len(files) - 3} more' if len(files) > 3 else '')
        return f'only files on the review skip list changed ({shown})'
    return None


def ao_binary():
    return os.environ.get('SHIP_AO') or 'ao'


def existing_run(pr_url, head):
    """AO's latest run on exactly this head of this PR, from `ao review ls --json`, or None."""
    listed = sh([ao_binary(), 'review', 'ls', '--json'])
    try:
        reviews = json.loads(listed.stdout).get('reviews', []) if listed.returncode == 0 else []
    except ValueError:
        return None
    for entry in reviews:
        run = entry.get('latestRun') or {}
        if entry.get('prUrl') == pr_url and run.get('targetSha') == head and run.get('status') != 'cancelled':
            return run
    return None


def from_run(run, head, effort):
    status, verdict = run.get('status'), run.get('verdict')
    state = verdict if status == 'complete' and verdict in FINISHED else ('failed' if status == 'failed' else 'running')
    return {'state': state, 'head': head, 'run': run.get('id'), 'effort': effort, 'reason': None}


def decide(previous, head, base, root='.'):
    """The review block for this head without starting anything: the one already on the receipt for this head, a skip, or None when
    a review has to be started."""
    if isinstance(previous, dict) and previous.get('head') == head and previous.get('state') not in (None, 'failed'):
        return previous
    patterns, _ = settings(root)
    why = skip_reason(changed_files(base), patterns)
    if why:
        return {'state': 'skipped', 'head': head, 'run': None, 'effort': None, 'reason': why}
    return None


def start(repo, pr, head, root='.'):
    """Starts AO's review of this head, once: a run AO already has for it is taken instead. Returns the review block."""
    _, effort = settings(root)
    if not shutil.which(ao_binary()):
        # AO was dropped on 2026-11-13; a Mac without it ships with no code review rather than crashing after a passed gate.
        return {'state': 'skipped', 'head': head, 'run': None, 'effort': None, 'reason': f'no `{ao_binary()}` on this machine'}
    url = f'https://github.com/{repo}/pull/{pr}'
    run = existing_run(url, head)
    if run:
        return from_run(run, head, effort)
    started = sh([ao_binary(), 'review', 'trigger', '--pr', url, '--effort', effort])
    said = (started.stdout + started.stderr).strip()
    if started.returncode:
        # AO refuses a head it already reviewed or is reviewing: that review is the one, and nothing new ran.
        if 'already' in said:
            run = existing_run(url, head)
            return (
                from_run(run, head, effort)
                if run
                else {'state': 'running', 'head': head, 'run': None, 'effort': effort, 'reason': said[-200:]}
            )
        return {'state': 'failed', 'head': head, 'run': None, 'effort': effort, 'reason': said[-300:] or f'exit {started.returncode}'}
    run = existing_run(url, head)
    return {'state': 'started', 'head': head, 'run': (run or {}).get('id'), 'effort': effort, 'reason': None}


def refresh(block, repo, pr):
    """A started review's verdict, read from AO with no new run; a finished or skipped block as it is."""
    if not block or block.get('state') not in ('started', 'running'):
        return block
    run = existing_run(f'https://github.com/{repo}/pull/{pr}', block['head'])
    return {**from_run(run, block['head'], block.get('effort')), 'run': run.get('id')} if run else block


def text(block):
    """One line for the thread and the page."""
    if not block:
        return 'not started'
    state = block['state']
    if state == 'skipped':
        return f'skipped: {block["reason"]}'
    if state == 'failed':
        return f'could not start: {block.get("reason")}'
    words = {'approved': 'approved', 'changes_requested': 'changes requested', 'started': 'started', 'running': 'running'}[state]
    return f'AO review {words} on {block["head"][:9]}' + (f' (effort {block["effort"]})' if block.get('effort') else '')
