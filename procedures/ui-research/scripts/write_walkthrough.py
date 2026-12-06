#!/usr/bin/env python3
"""Writes walkthrough.json, the record of trying each product for real: every job a user does on the screen, done in every product from
start to finish after the owner's sign-in, every distinct screen in flow order with its screenshot, and the job-by-product matrix that
research.md and the references read.

stdin:  {"state": {"folder": str, "crawl_file": str, "jobs": [{"id", "job", "done_when"}],
                   "walks": [{"name", "flows": [{"flow", "job", "status", "account", "owner", "reason", "unseen": {state: why},
                                                 "steps": [{"action", "url", "saw", "screenshot", "gate", "state", "blocker"}]}]}]}}
stdout: {"walkthrough_file": str, "flows": int}

Jobs: at least four, each with what done looks like. Every product the crawl read is tried on every job: each product has a flow for each
job id (other flows, such as the sign-up, are allowed too). A flow's status is
- `done`: walked to the job's end. It holds an `end` step (the screen where the job is done) past the sign-in, and the job's states: an
  `empty`, a `filled`, an `error` and a `settings` screen, each a step's `state`, or named in `unseen` with why it could not be shown;
- `blocked`: the product stopped the job (a paywall, a locked feature, a dead end); `reason` says what, and a step shows it;
- `needs-account`: stopped at a sign-in the owner must open; `account` says what. Any such flow stops the run with the list to ask for;
- `declined`: the owner said no to the account; `owner` quotes the answer. A declined flow with no `job` declines the whole product, which
  then needs no flow per job and shows as declined on every job.
A step's `blocker` notes friction met on the way (a paywall prompt, a required field, a dead link) and goes into the matrix.

Screenshots are shots/<product>/NN-<what>.jpg (or .png) under the folder, numbered in flow order. A step marked `gate` is a sign-in,
registration or verification screen: recorded, never counted as a step to the end, never a reference. The matrix gives, per job and
product, the status, the steps from the flow's first screen past the sign-in to its end screen, the end screen and the blockers.
"""

import json
import sys
from pathlib import Path

from common import finish, state



def asks_of(walks):
    """Each account the owner must be asked for: one line per flow stopped at a sign-in."""
    return [
        f'{walk.get("name")}, {flow.get("flow") or flow.get("job") or "a flow"}: needs {(flow.get("account") or "an account").strip()}'
        for walk in walks
        for flow in walk.get('flows') or []
        if flow.get('status') == 'needs-account'
    ]


def declined(walk):
    """The owner's no to the product as a whole: a declined flow that names no job."""
    return next((f for f in walk.get('flows') or [] if f.get('status') == 'declined' and not f.get('job')), None)


def matrix_of(jobs, walks):
    rows = []
    for job in jobs:
        for walk in walks:
            flow = next((f for f in walk['flows'] if f.get('job') == job['id']), None) or declined(walk)
            past = [step for step in flow.get('steps') or [] if not step.get('gate')]
            end = next((n for n, step in enumerate(past, 1) if step.get('state') == 'end'), None)
            rows.append({
                'job': job['id'], 'product': walk['name'], 'status': flow['status'],
                'steps': end if flow['status'] == 'done' else None,
                'end': past[end - 1]['screenshot'] if flow['status'] == 'done' else None,
                'reason': flow.get('reason') or flow.get('owner') or '',
                'blockers': [step['blocker'] for step in flow.get('steps') or [] if (step.get('blocker') or '').strip()],
                'unseen': flow.get('unseen') or {},
            })  # fmt: skip
    return rows


def main():
    current = state()
    folder = Path(current['folder'])
    # The completeness checks were retired in the rule audit (owner, 6 Dec 2026); what a full walk holds is in the docstring and SKILL.md.
    asks = asks_of(current['walks'])
    if asks:
        print(
            'ui-research: these accounts are still needed from the owner (never type a password; the owner signs in, '
            "then finish the flow and run this step again, or record the owner's no as declined):\n" + '\n'.join(asks),
            file=sys.stderr,
        )
    path = folder / 'walkthrough.json'
    try:
        record = {'jobs': current['jobs'], 'products': current['walks'], 'matrix': matrix_of(current['jobs'], current['walks'])}
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n')
    except (AttributeError, KeyError, TypeError) as error:
        print(f'ui-research: walkthrough.json was not written ({type(error).__name__}: {error}).', file=sys.stderr)
        finish(walkthrough_file=None, flows=0)
        return
    finish(walkthrough_file=str(path), flows=sum(len(walk['flows']) for walk in current['walks']))


if __name__ == '__main__':
    main()
