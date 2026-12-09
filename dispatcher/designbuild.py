"""An approved design merged as a docs-only PR gets its build ticket (owner, 9 Dec 2026: "a LOT of the stuff I've given out are
forgotten"). carehub#1133, carehub#1261, paino#197 and braise-ai#6 closed when their design doc merged (ADR 0018 finished the task) and
nothing ever built them. One step:build ticket names the doc and "parent #n" (ADR 0030); its worker closes it with the reason when the
design builds nothing. Plain code, no model call."""
import re

DESIGN = re.compile(r'(^|/)docs/(?!research/)(.*/)?[^/]*design[^/]*\.md$')
LISTED = re.compile(r'(?mi)^\s*[-*]\s*(\[[ x]\]\s*)?(\S+/\S+)?#\d+')


def needs_build(task, files, tasks) -> list:
    """The design docs the merged PR added, when no ticket names the task as its parent and its body lists none; else []."""
    from .ledger import parent_of
    if any(c.repo == task.repo and parent_of(c) == task.number for c in tasks) or LISTED.search(task.body or ''):
        return []
    return [f for f in files if DESIGN.search(f)]


def file(task, pr, docs, gh) -> str:
    labels = ['step:build', 'approved:grill'] + (['approved:prototype'] if 'prototype' in task.approvals else []) + (['ui'] if task.ui else [])
    body = (f'Build the approved design of #{task.number} (parent #{task.number}), merged as docs-only PR #{pr}: '
            + ', '.join(f'`{d}`' for d in docs) + '.\n\nThe design doc is the spec. If it decides nothing is built (parked, dropped), '
            'close this issue with that reason.\n\nFiled when the design merged (dispatcher/designbuild.py).')
    return gh('issue', 'create', '-R', task.repo, '--title', f'Build: {task.title}'[:180], '--body', body,
              *[a for l in labels for a in ('--label', l)]).strip().splitlines()[-1]
