"""The retro (#561, ADR 0025): when a PR merges the dispatcher picks about one task in `sample` for a retro, those with friction always.
Friction = a Send back, a failed verify, more than one rework or the `friction` label; a critic Must-Fix is noted beside them but alone
starts no retro (owner, 7 Dec 2026). The pick is a hash
of the task id, so a repeated tick or a second look gives the same answer and no state is kept. A retro task never gets a retro."""
from __future__ import annotations

import re
import zlib
from typing import List

REWORK = re.compile(r'^dispatch: (merge-gate|verify|prototype-gate) -> (build|prototype):', re.M)
FAILED_VERIFY = re.compile(r'^dispatch: verify -> build:', re.M)


def friction(comments, labelled: bool = False) -> List[str]:
    """Why this task was hard, from its issue: the reasons, empty when it went clean."""
    text = '\n'.join(c.get('body', '') for c in comments)
    why = ['friction label'] if labelled else []
    if re.search(r'^dispatch: merge-gate -> build:', text, re.M):
        why.append('sent back at the merge gate')
    if FAILED_VERIFY.search(text):
        why.append('failed verify')
    if len(REWORK.findall(text)) > 1:
        why.append('more than one rework')
    from . import shouldfix
    if any((got or {}).get('must_fix') for got in shouldfix.parse_all(comments)):
        why.append('critic Must-Fix')       # the critic's own count, recorded from its manifest (sf#918: never words in a comment)
    return why


def sampled(task_id: str, sample: int) -> bool:
    return sample > 0 and zlib.crc32(task_id.encode()) % sample == 0


def decide(task, sample: int):
    """(wanted, reason). No retro of a retro, and none without a merged PR to read."""
    if task.retro or not task.artifacts.get('pr'):
        return False, ''
    # A critic Must-Fix alone starts no retro (owner, 7 Dec 2026: 15 of 22 retros came from it alone): a Must-Fix caught and fixed is
    # the critic working. It still names itself beside a reason that starts one (a Send back, a failed verify, a rework, the label).
    if [w for w in task.friction if w != 'critic Must-Fix']:
        return True, 'friction: ' + ', '.join(task.friction)
    return (True, f'sampled (one in {sample})') if sampled(task.id, sample) else (False, '')
