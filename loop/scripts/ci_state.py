"""What one hosted check on a commit says: passed, failed, pending or not-run (owner, 2026-11-13).

Hosted CI is optional; the local gate and its receipt are the truth. A GitHub Actions job that never started still reports a
completed check run with conclusion `failure`: GitHub refused it for billing ("recent account payments have failed or your spending
limit needs to be increased"), or it had no runner. That is NOT RUN, never a failure and never a blocker. Only a check that really ran
and failed counts as `failed`. Every script that reads check runs or commit statuses to decide whether a PR is ready (bin/ship pr-ready,
ghcache's ci summary, the merge button, factory-status) asks here instead of reading conclusions itself.

  check_state(run, annotations=None, job=None)    one check run (REST /commits/{sha}/check-runs item)
  status_state(status)                            one commit status (REST /commits/{sha}/status item)
  needs_evidence(run)                             True when only its annotations or job can say whether it ran
  commit_states(get, repo, sha)                   [(name, state, why)] for every check on `sha`; `get(path)` is the caller's REST GET
  summary(states)                                 SUCCESS, FAILURE, PENDING, NOT_RUN or NONE; only `failed` makes FAILURE

The module asks GitHub nothing itself: commit_states takes the caller's GET (ETag-cached, quota floor), so one PR costs the reads the
caller already makes, plus one annotations read for each Actions run that failed in a way only its annotations explain.
Runs on macOS's /usr/bin/python3 (3.9).
"""

import re

PASSED, FAILED, PENDING, NOT_RUN = 'passed', 'failed', 'pending', 'not-run'
LABEL = {PASSED: 'passed', FAILED: 'failed', PENDING: 'running', NOT_RUN: 'CI not run'}

# GitHub's annotation when it refused to start a job, and the other ways a job is refused before it runs.
NOT_STARTED = re.compile(
    r'recent account payments have failed|spending limit needs to be increased|job was not started|'
    r'no runner|could not find any runners|startup failure',
    re.IGNORECASE,
)
BILLING = re.compile(r'recent account payments have failed|spending limit needs to be increased', re.IGNORECASE)
OK = ('success', 'neutral', 'skipped')
# Conclusions that are no verdict on the code: GitHub never ran it, or something else stopped it.
NO_VERDICT = ('startup_failure', 'cancelled', 'stale', 'action_required')
ACTIONS = 'github-actions'


def _text(run):
    output = run.get('output') or {}
    return ' '.join(str(output.get(key) or '') for key in ('title', 'summary', 'text'))


def needs_evidence(run):
    """A completed GitHub Actions run that failed with no output of its own: only its annotations (or its job) say whether it ran."""
    return (
        run.get('status') in (None, 'completed')
        and run.get('conclusion') not in OK + NO_VERDICT
        and ((run.get('app') or {}).get('slug') in (None, ACTIONS))
        and not NOT_STARTED.search(_text(run))
        and bool((run.get('output') or {}).get('annotations_count'))
    )


def check_state(run, annotations=None, job=None):
    """(state, why) of one check run. `annotations` is its annotations list and `job` its Actions job, when the caller read them."""
    if run.get('status') not in (None, 'completed') or not run.get('conclusion'):
        return PENDING, run.get('status') or 'queued'
    conclusion = run.get('conclusion') or ''
    if conclusion in OK:
        return PASSED, conclusion
    if conclusion in NO_VERDICT:
        return NOT_RUN, conclusion
    said = ' '.join(str(a.get('message') or '') for a in annotations or [])
    text = _text(run) + ' ' + said
    if BILLING.search(text):
        return NOT_RUN, 'billing'
    if NOT_STARTED.search(text):
        return NOT_RUN, 'never started'
    if job is not None and not job.get('steps') and not job.get('runner_name'):
        return NOT_RUN, 'zero steps'
    return FAILED, conclusion or 'failure'


def status_state(status):
    """(state, why) of one commit status."""
    state = status.get('state') or ''
    if state == 'success':
        return PASSED, state
    if state in ('failure', 'error'):
        return FAILED, state
    return PENDING, state or 'pending'


def commit_states(get, repo, sha):
    """[(name, state, why)] for every check run and commit status on `sha`. `get(path)` returns the JSON of one REST GET."""
    found = []
    runs = (get(f'repos/{repo}/commits/{sha}/check-runs?per_page=100') or {}).get('check_runs') or []
    for run in runs:
        annotations = get(f'repos/{repo}/check-runs/{run["id"]}/annotations') if needs_evidence(run) and run.get('id') else None
        found.append((run.get('name') or '?', *check_state(run, annotations)))
    for status in (get(f'repos/{repo}/commits/{sha}/status') or {}).get('statuses') or []:
        found.append((status.get('context') or '?', *status_state(status)))
    return found


def summary(states):
    """One word for a commit: FAILURE only when a check really ran and failed; NOT_RUN when nothing ran; NONE when there is nothing."""
    kinds = list(states)
    if not kinds:
        return 'NONE'
    if FAILED in kinds:
        return 'FAILURE'
    if PENDING in kinds:
        return 'PENDING'
    if PASSED in kinds:
        return 'SUCCESS'
    return 'NOT_RUN'


def page_label(states):
    """What a review page or status line shows for hosted CI: 'CI not run' when nothing ran, never a blocker."""
    word = summary(states)
    return {'FAILURE': 'CI failed', 'PENDING': 'CI running', 'SUCCESS': 'CI passed'}.get(word, 'CI not run')
