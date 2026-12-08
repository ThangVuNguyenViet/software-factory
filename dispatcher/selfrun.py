"""software-factory work never waits on the owner (owner, 8 Dec 2026, GOD memory e158: "Software factory work are the kind of low critical
work, that should be auto do & done & merge ... As long as they SAVE ME TOKENS"). For a task in ThangVuNguyenViet/software-factory:

- the grill: the design session answers its own questions with its recommendations (one round, no grill-with-ui page, no grill-ready),
  writes the design doc as the spec and runs `bin/dispatch approve <task> grill --by agent`; no grill page ever opens for the owner;
- the prototype gate is passed with the grill (no prototype step);
- verify is unchanged: the implementor's critic-decide, one critic per head;
- the merge gate: no review page; the dispatcher records approved:merge itself once the head is verified (critic-decide small for this
  head, or the critic verified this patch) and its checks are green, and merges. A red or pending check, or a head nobody verified, waits.
  A Must-Fix that needs a human goes back through verify-failed, and the rework cap still stops the task for the owner.

Every other repo keeps the owner's gates unchanged. Plain code, no model call."""
from __future__ import annotations

from typing import Optional

BY = 'dispatcher (software-factory work: no owner gate, owner 8 Dec 2026)'


def factory(repo: str) -> bool:
    return (repo or '').lower().rstrip('/').endswith('/software-factory')


def verified(task) -> bool:
    """The PR head was judged once: critic-decide small for this head, the critic verified this patch, or a conflict fix of a verified PR."""
    if task.critic == 'small':
        return True
    if task.patch and task.artifacts.get('verified-patch') == task.patch:
        return True
    return bool(task.artifacts.get('conflict-fix') and task.artifacts.get('verified-patch'))


def merge_blocker(task, checks_green: bool) -> Optional[str]:
    """Why a software-factory PR at the merge gate cannot merge yet, or None when it merges now (no owner page either way)."""
    if not task.artifacts.get('pr') or not task.head:
        return 'no PR head read yet'
    if not verified(task):
        return f'head {task.head[:8]} is not verified (critic-decide small for this head, or the critic\'s verify of this patch)'
    if not checks_green:
        return f'PR #{task.artifacts["pr"]} has a failing or pending check at head {task.head[:8]}'
    return None


def stale_or_red(task, checks_green: bool) -> Optional[str]:
    """Just before the merge: a red or pending check stops it, and so does a head that moved after the dispatcher's own approval to a
    patch nobody verified. An owner's Merge on an unverified head stands, as in every repo."""
    if not checks_green:
        return f'PR #{task.artifacts.get("pr")} has a failing or pending check at head {(task.head or "?")[:8]}'
    auto = task.artifacts.get('self-merge-head')
    if auto and task.head and auto != task.head and not verified(task):
        return f'head moved from the verified {auto[:8]} to {task.head[:8]}, which nobody verified'
    return None


def gate_wait(task, gate: str) -> str:
    """What a software-factory task waits on where another repo would open an owner page."""
    if gate == 'grill':
        return ('software-factory work: the design session answers its own grill and runs `bin/dispatch approve '
                f'{task.id} grill --by agent`; no grill page for the owner')
    if gate == 'merge':
        return 'software-factory work: merges on green checks at a verified head; no review page'
    return f'software-factory work: no {gate} page for the owner'


def merge_answer(task) -> str:
    return (f'Merge (automatic): software-factory work merges on green checks at its verified head {task.head}, with no owner page '
            '(owner, 8 Dec 2026).')


GRILL_BRIEF = ('This is software-factory work (owner, 8 Dec 2026: it never waits on him and must save tokens). Run the grill without '
               'him: answer every question yourself with your recommendation, in one round, with no grill-with-ui page, no `bin/dispatch '
               'grill-ready` and no `bin/dispatch ask` (ask only when a choice cannot be undone: lost data, money, or another product\'s '
               'users). Put the design doc into the issue body as the spec (`gh issue edit <n> --body-file <doc>`), then run `bin/dispatch '
               'approve <task> grill --answer "Approve spec (the agent\'s own answers)" --by agent`. No prototype, no research worker '
               'unless the answer is not on this machine.\n')

BUILD_BRIEF = ('This is software-factory work (owner, 8 Dec 2026): build no review page; run `bin/dispatch worker-done <task> --role build '
               '--pr <n>` without --review-page. critic-decide still runs once per head; the dispatcher merges on green checks at the '
               'verified head, with no owner page.\n')


def brief(task, role: str) -> str:
    if not factory(task.repo):
        return ''
    if role in ('grill', 'prototype'):
        return GRILL_BRIEF
    if role == 'build':
        return BUILD_BRIEF
    return ''
