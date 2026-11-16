#!/usr/bin/env python3
"""Writes walkthrough.json, the record of using each product by hand: every flow walked (sign up, onboarding, the first core task, each
feature in scope), every step of it with its screenshot, and every flow that stopped at a sign-up or login the owner must open.

stdin:  {"state": {"folder": str, "crawl_file": str,
                   "walks": [{"name", "flows": [{"flow", "status", "account", "owner",
                                                 "steps": [{"action", "url", "saw", "screenshot"}]}]}]}}
stdout: {"walkthrough_file": str, "flows": int}

status is `done` (walked to its end), `needs-account` (stopped at a sign-up, login or paywall; `account` says what account it needs) or
`declined` (the owner was asked and said no; `owner` quotes the answer). Every product the crawl read is walked: research uses all of a
product, not its pages alone. The step fails when a product has no walk, a walked flow has no steps, a step's screenshot is missing, or any
flow still needs an account: that failure is the stop, and its message is what to ask the owner. Once the owner signs in, finish the flow
and run the step again.
"""

import json
import sys
from pathlib import Path

from common import finish, state

STATUSES = ('done', 'needs-account', 'declined')


def shot_of(folder, screenshot):
    path = Path(screenshot or '')
    return path if path.is_absolute() else folder / path


def problems_of(walks, products, folder):
    """(problems, asks): what is wrong with the record, and each account the owner must be asked for."""
    problems, asks = [], []
    walked = {walk.get('name') for walk in walks}
    problems += [f'{name}: not walked; use the product, not only its pages' for name in products if name not in walked]
    for walk in walks:
        name = walk.get('name')
        if name not in products:
            problems.append(f'{name!r}: no product of that name in crawl.json')
            continue
        if not walk.get('flows'):
            problems.append(f'{name}: no flows walked')
        for flow in walk.get('flows') or []:
            label = f'{name}, {flow.get("flow") or "a flow with no name"}'
            status = flow.get('status')
            if status not in STATUSES:
                problems.append(f'{label}: status {status!r} is not one of {", ".join(STATUSES)}')
            if status == 'needs-account':
                asks.append(f'{label}: needs {(flow.get("account") or "an account").strip()}')
            if status == 'declined' and not (flow.get('owner') or '').strip():
                problems.append(f'{label}: declined without the owner\'s answer; quote it in `owner`')
            if status == 'done' and not flow.get('steps'):
                problems.append(f'{label}: done with no steps')
            for number, step in enumerate(flow.get('steps') or [], 1):
                for key in ('action', 'saw', 'screenshot'):
                    if not (step.get(key) or '').strip():
                        problems.append(f'{label}, step {number}: no {key}')
                if (step.get('screenshot') or '').strip() and not shot_of(folder, step['screenshot']).is_file():
                    problems.append(f'{label}, step {number}: {step["screenshot"]} does not exist')
    return problems, asks


def main():
    current = state()
    folder = Path(current['folder'])
    crawl = json.loads(Path(current['crawl_file']).read_text())
    products = [product['name'] for product in crawl['products']]
    problems, asks = problems_of(current['walks'], products, folder)
    if problems:
        sys.exit('ui-research: the walkthrough is not complete:\n' + '\n'.join(problems))
    if asks:
        sys.exit(
            'ui-research: stop and ask the owner for these accounts (never skip a flow, never type a password; the owner signs in, '
            'then finish the flow and run this step again, or record the owner\'s no as declined):\n' + '\n'.join(asks)
        )
    path = folder / 'walkthrough.json'
    path.write_text(json.dumps({'products': current['walks']}, indent=2) + '\n')
    finish(walkthrough_file=str(path), flows=sum(len(walk['flows']) for walk in current['walks']))


if __name__ == '__main__':
    main()
