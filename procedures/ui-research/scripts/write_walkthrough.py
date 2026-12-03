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
import re
import sys
from pathlib import Path

from common import finish, state

STATUSES = ('done', 'blocked', 'needs-account', 'declined')
STATES = ('empty', 'filled', 'error', 'settings')
SHOT = re.compile(r'^shots/[a-z0-9-]+/\d{2,3}-[a-z0-9-]+\.(jpe?g|png)$')
MIN_JOBS = 4


def shot_of(folder, screenshot):
    path = Path(screenshot or '')
    return path if path.is_absolute() else folder / path


def job_problems(jobs):
    problems = []
    if len(jobs) < MIN_JOBS:
        problems.append(f'{len(jobs)} job(s); list at least {MIN_JOBS} jobs a user does on this screen')
    ids = [job.get('id') for job in jobs]
    problems += [f'job id {i!r} is used twice' for i in sorted({i for i in ids if ids.count(i) > 1}, key=str)]
    for job in jobs:
        for key in ('id', 'job', 'done_when'):
            if not (job.get(key) or '').strip():
                problems.append(f'job {job.get("id") or job.get("job")!r}: no {key}')
    return problems


def step_problems(label, flow, folder):
    problems = []
    for number, step in enumerate(flow.get('steps') or [], 1):
        for key in ('action', 'saw', 'screenshot'):
            if not (step.get(key) or '').strip():
                problems.append(f'{label}, step {number}: no {key}')
        if step.get('state') not in (None, 'end', *STATES):
            problems.append(f'{label}, step {number}: state {step["state"]!r} is not end, {", ".join(STATES)}')
        shot = (step.get('screenshot') or '').strip()
        if shot and not SHOT.match(shot):
            problems.append(f'{label}, step {number}: {shot} is not shots/<product>/NN-<what>.jpg or .png')
        elif shot and not shot_of(folder, shot).is_file():
            problems.append(f'{label}, step {number}: {shot} does not exist')
    return problems


def flow_problems(label, flow, folder):
    """(problems, ask) for one flow."""
    status = flow.get('status')
    problems = step_problems(label, flow, folder)
    if status not in STATUSES:
        return problems + [f'{label}: status {status!r} is not one of {", ".join(STATUSES)}'], None
    past = [step for step in flow.get('steps') or [] if not step.get('gate')]
    if status == 'needs-account':
        return problems, f'{label}: needs {(flow.get("account") or "an account").strip()}'
    if status == 'declined' and not (flow.get('owner') or '').strip():
        problems.append(f"{label}: declined without the owner's answer; quote it in `owner`")
    if status == 'blocked':
        if not (flow.get('reason') or '').strip():
            problems.append(f'{label}: blocked without a reason; say what stopped it (a paywall, a locked feature, a dead end)')
        if not flow.get('steps'):
            problems.append(f'{label}: blocked with no screen showing what stopped it')
    if status == 'done' and flow.get('job'):
        if not any(step.get('state') == 'end' for step in past):
            problems.append(f'{label}: done with no end screen past the sign-in; mark the screen where the job is done `"state": "end"`')
        seen = {step.get('state') for step in past}
        unseen = flow.get('unseen') or {}
        for name in STATES:
            if name not in seen and not (unseen.get(name) or '').strip():
                problems.append(f'{label}: no {name} screen; walk to it, or say in `unseen` why it cannot be shown')
    return problems, None


def problems_of(jobs, walks, products, folder):
    """(problems, asks): what is wrong with the record, and each account the owner must be asked for."""
    problems, asks = job_problems(jobs), []
    ids = {job.get('id') for job in jobs}
    walked = {walk.get('name') for walk in walks}
    problems += [f'{name}: not tried; try the product on every job, not only read its pages' for name in products if name not in walked]
    for walk in walks:
        name = walk.get('name')
        if name not in products:
            problems.append(f'{name!r}: no product of that name in crawl.json')
            continue
        flows = walk.get('flows') or []
        covered = {flow.get('job') for flow in flows}
        if declined(walk):
            covered |= {job.get('id') for job in jobs}
        problems += [f'{name}: no flow for the job {job["job"]!r} ({job["id"]})' for job in jobs if job.get('id') not in covered]
        problems += [
            f'{name}: flow {f.get("flow")!r} names the job {f["job"]!r}, which is not a job'
            for f in flows
            if f.get('job') and f['job'] not in ids
        ]
        past = [step for flow in flows if flow.get('status') == 'done' for step in flow.get('steps') or [] if not step.get('gate')]
        if any(flow.get('status') == 'done' for flow in flows) and not past:
            problems.append(f'{name}: only sign-in screens were walked; walk the product past its login')
        for flow in flows:
            found, ask = flow_problems(f'{name}, {flow.get("flow") or flow.get("job") or "a flow with no name"}', flow, folder)
            problems += found
            asks += [ask] if ask else []
    return problems, asks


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
    crawl = json.loads(Path(current['crawl_file']).read_text())
    products = [product['name'] for product in crawl['products']]
    problems, asks = problems_of(current['jobs'], current['walks'], products, folder)
    # Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): both are said, and the walkthrough is written anyway.
    if problems:
        print('ui-research: warning (advisory): the walkthrough is not complete:\n' + '\n'.join(problems), file=sys.stderr)
    if asks:
        print(
            'ui-research: warning (advisory): these accounts are still needed from the owner (never type a password; the owner signs in, '
            "then finish the flow and run this step again, or record the owner's no as declined):\n" + '\n'.join(asks),
            file=sys.stderr,
        )
    path = folder / 'walkthrough.json'
    try:
        record = {'jobs': current['jobs'], 'products': current['walks'], 'matrix': matrix_of(current['jobs'], current['walks'])}
        path.write_text(json.dumps(record, indent=2, ensure_ascii=False) + '\n')
    except (AttributeError, KeyError, TypeError) as error:
        # An incomplete walk can leave nothing to build the matrix from; the warnings above say what is missing.
        print(f'ui-research: warning (advisory): walkthrough.json was not written ({type(error).__name__}: {error}).', file=sys.stderr)
        finish(walkthrough_file=None, flows=0)
        return
    finish(walkthrough_file=str(path), flows=sum(len(walk['flows']) for walk in current['walks']))


if __name__ == '__main__':
    main()
