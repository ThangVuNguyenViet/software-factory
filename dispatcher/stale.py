"""sf#893 (carehub#1290 T7, owner q8 "accept A"): a PR left 2 days is brought up to date with main by its implementor, or closed by
the loop with a note. Plain code, no model call.

Each tick, for every repo on the rule's list (CareHub is the pilot), GitHub's open PRs are read once. An open, non-draft PR whose head
commit is `days` old:
- belongs to an open task (its `pr` artifact): the task's implementor gets one handoff for that head (kept in the issue's artifacts as
  `stale-asked-<head>`, so a tick never sends it twice); the same head `close_after_days` after the handoff is closed with a note and
  the task stops for the owner;
- belongs to a closed task (its branch names the issue, and that issue carries a step: label): closed with a note at once.
Drafts are left alone, and so is every PR whose task waits on the owner: at the merge gate, stopped (needs:owner) or held."""
from __future__ import annotations

import calendar
import re
import time
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

ASKED = 'stale-asked-'          # + the head's first 12 characters: when the implementor was handed this head (epoch seconds)
CLOSED = 'stale-closed'         # the PR the loop closed; the stopped task's page reads it
OWNER_WAITS = ('merge-gate', 'done')
RULE = 'owner, carehub#1290 q8: a PR left open 2 days is brought up to date by its implementor or closed by the loop with a note'


@dataclass(frozen=True)
class Rule:
    repos: Tuple[str, ...] = ()     # the repos it runs on (CareHub is the pilot, dispatcher.yaml stale_pr)
    days: float = 2                 # a PR whose head is this old gets the implementor's handoff
    close_after_days: float = 1     # the same head this long after the handoff is closed

    @classmethod
    def from_dict(cls, data: Optional[dict]) -> 'Rule':
        data = data or {}
        return cls(repos=tuple(data.get('repos') or ()), days=float(data.get('days', 2)),
                   close_after_days=float(data.get('close_after_days', 1)))


@dataclass(frozen=True)
class Act:
    kind: str                   # 'handoff' | 'close'
    pr: int
    head: str
    age_days: float
    task: object = None         # the open task, None for a PR whose task is closed
    issue: Optional[int] = None  # the closed task's issue number
    asked_at: Optional[float] = None


def head_time(row: dict) -> Optional[float]:
    """Epoch seconds of the PR's head commit (GitHub's committedDate: a merge of main or a rebase makes a new one)."""
    commits = row.get('commits') or []
    head = row.get('headRefOid')
    pick = next((c for c in reversed(commits) if c.get('oid') == head), commits[-1] if commits else None)
    stamp = (pick or {}).get('committedDate')
    if not stamp:
        return None
    try:
        return float(calendar.timegm(time.strptime(stamp.replace('.000', '')[:19] + 'Z', '%Y-%m-%dT%H:%M:%SZ')))
    except ValueError:
        return None


def issue_of_branch(repo: str, branch: str) -> Optional[int]:
    """The issue a task branch names: Orca's `<user>/<repo>-<issue>-<role>`."""
    name = re.escape(repo.split('/')[-1])
    got = re.search(rf'(?:^|/){name}-(\d+)-[a-z][a-z-]*$', branch or '')
    return int(got.group(1)) if got else None


def waits_on_owner(task) -> bool:
    return task.step in OWNER_WAITS or bool(getattr(task, 'stopped', False)) or bool(getattr(task, 'held', False))


def plan(repo: str, prs, tasks, now: float, rule: Rule, closed_task: Callable[[int], bool] = lambda n: False) -> list:
    """What to do with each open PR of `repo` this tick: a list of Act. `closed_task(issue)` says whether that issue is a closed task;
    it is asked only for a stale PR no open task owns."""
    tasks = [t for t in tasks if t.repo == repo]
    by_pr = {str(t.artifacts.get('pr')): t for t in tasks if t.artifacts.get('pr')}
    acts = []
    for row in prs:
        if row.get('isDraft'):
            continue
        at = head_time(row)
        head = row.get('headRefOid') or ''
        if at is None or not head or now - at < rule.days * 86400:
            continue
        age = (now - at) / 86400
        number = int(row['number'])
        task = by_pr.get(str(number))
        if task is not None:
            if waits_on_owner(task):
                continue
            asked = task.artifacts.get(ASKED + head[:12])
            if not asked:
                acts.append(Act('handoff', number, head, age, task=task))
            elif now - float(asked) >= rule.close_after_days * 86400:
                acts.append(Act('close', number, head, age, task=task, asked_at=float(asked)))
            continue
        issue = issue_of_branch(repo, row.get('headRefName') or '')
        if issue is not None and not any(t.number == issue for t in tasks) and closed_task(issue):
            acts.append(Act('close', number, head, age, issue=issue))
    return acts


def _day(epoch: float) -> str:
    return time.strftime('%d %b %Y', time.gmtime(epoch))


def handoff_text(act: Act, rule: Rule, repo: str) -> str:
    return (f'Task {act.task.id}: PR #{act.pr} has had no new commit for {act.age_days:.0f} days (head {act.head[:8]}). Bring it up to '
            f'date: check out the PR branch, `git fetch origin && git merge origin/main`, resolve any conflict, run the tests and push. '
            f'If the work is no longer wanted, say why in a state comment (`bin/dispatch state {act.task.id} ...`). When the head has not '
            f'moved {rule.close_after_days:g} day(s) from now, the dispatcher closes PR #{act.pr} with a note and the ticket waits for '
            f'the owner ({RULE}).\n')


def close_note(act: Act, rule: Rule, repo: str) -> str:
    if act.task is None:
        return (f'Closed by the dispatcher: its task {repo}#{act.issue} is closed, and this PR has had no new commit for '
                f'{act.age_days:.0f} days (head {act.head[:8]}). Rule ({RULE}).')
    return (f'Closed by the dispatcher: this PR has had no new commit for {act.age_days:.0f} days (head {act.head[:8]}); its '
            f'implementor was asked on {_day(act.asked_at)} to merge main and push, and the head has not moved since. Rule ({RULE}). '
            f'The ticket {act.task.id} waits for the owner: Send back reopens this PR for its implementor.')
