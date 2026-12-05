"""`dispatch adopt <item>` (ticket #524): an open Orca item from queue.mjs's time becomes a GitHub issue the dispatcher moves. The item is
read with `orca bot item show <n> --json` (on the Mac) or from --file. The issue carries a marker comment so adopting twice finds the
same issue. It starts at the grill; --step carries it further only with the owner's answer, which is recorded for every gate before
that step (the dispatcher never passes a gate without one)."""
from __future__ import annotations

import json
import re
import subprocess
from typing import Optional

from . import ledger
from . import steps as stepmod


def marker(item) -> str:
    return f'<!-- adopted-from: orca-item-{item} -->'


def read_item(item: str, file: Optional[str]) -> dict:
    if file:
        with open(file) as handle:
            return json.load(handle)
    done = subprocess.run(['orca', 'bot', 'item', 'show', str(item), '--json'], capture_output=True, text=True, check=False)
    if done.returncode:
        raise ledger.GhError(f'orca bot item show {item}: {(done.stderr or done.stdout).strip()}')
    data = json.loads(done.stdout)
    data = data.get('result', data) if isinstance(data.get('result'), dict) else data    # Orca wraps it: {ok, result: {item}}
    return data.get('item', data)


def _comment_text(c) -> str:
    return c if isinstance(c, str) else str(c.get('text') or c.get('body') or c.get('comment') or '')


def body_for(item: str, data: dict) -> str:
    parts = [str(data.get('description') or data.get('body') or '').strip()]
    if data.get('doneMeans'):
        parts.append('Done means: ' + str(data['doneMeans']).strip())
    if data.get('question'):
        parts.append('Open question on the Orca item: ' + str(data['question']).strip())
    notes = [_comment_text(c).strip() for c in data.get('comments') or []]
    if any(notes):
        parts.append('Comments on the Orca item:\n\n' + '\n\n'.join('> ' + n.replace('\n', '\n> ') for n in notes if n))
    parts.append(f'Adopted from Orca item {item} (status: {data.get("status", "unknown")}).\n{marker(item)}')
    return '\n\n'.join(p for p in parts if p)


def existing(repo: str, item: str) -> Optional[int]:
    out = ledger.gh('issue', 'list', '-R', repo, '--state', 'all', '--limit', '500', '--json', 'number,body')
    return next((i['number'] for i in json.loads(out or '[]') if marker(item) in (i.get('body') or '')), None)


def prior_work(repo: str, item: str) -> list:
    """PRs (any state) that name this Orca item in their branch, title or body. Adopting without this check turned shipped work into
    "Start?" asks (owner, 5 Dec 2026: 20 of 29 adopted items were done, superseded or had PRs open)."""
    pat = re.compile(rf'(item[-_ ]?#?{re.escape(str(item))}\b|item-{re.escape(str(item))}-|orca-item-{re.escape(str(item))}\b)', re.I)
    out = ledger.gh('pr', 'list', '-R', repo, '--state', 'all', '--limit', '500', '--json', 'number,state,title,headRefName,body')
    return [f"#{p['number']} {p['state'].lower()}" for p in json.loads(out or '[]')
            if pat.search(f"{p.get('headRefName', '')} {p.get('title', '')} {p.get('body') or ''}")]


def adopt(config, repo: str, item: str, data: dict, step: str, ui: bool, answer: Optional[str], pr: Optional[str], dry_run: bool,
          hold: bool = False) -> dict:
    if config.step(step) is None:
        raise ledger.GateRefused(f'adopt: "{step}" is not a step')
    gates = [s.gate for s in stepmod.gates_before(config, step, ui)]
    if gates and not (answer or '').strip():
        raise ledger.GateRefused(f'adopt: {step} is past the {", ".join(gates)} gate; give the owner\'s answer with --answer')
    title = str(data.get('title') or f'Orca item {item}')
    if dry_run:
        return {'action': 'adopt', 'item': item, 'title': title, 'step': step, 'gates': gates, 'hold': hold, 'dry_run': True}
    found = existing(repo, item)
    if found:
        return {'action': 'adopt-exists', 'item': item, 'issue': f'{repo}#{found}'}
    if not pr:
        hits = prior_work(repo, item)
        if hits:
            raise ledger.GateRefused(f'adopt: item {item} already has work: {", ".join(hits)}. If it is done, do not adopt it; if a PR is still '
                                     'open, adopt at that PR\'s step with --pr <n>; never as a fresh task.')
    ledger.ensure_label(repo, f'step:{step}')
    # --hold: the issue waits for the owner (needs:owner), so adopting a backlog starts no worker until he picks it
    labels = [f'step:{step}'] + (['ui'] if ui else []) + ([ledger.STOPPED] if hold else [])
    if hold:
        ledger.ensure_label(repo, ledger.STOPPED)
    if ui:
        ledger.ensure_label(repo, 'ui')
    out = ledger.gh('issue', 'create', '-R', repo, '--title', title, '--body', body_for(item, data), *[x for l in labels for x in ('--label', l)])
    number = int(re.search(r'/issues/(\d+)', out).group(1))
    task = next(t for t in ledger.load([repo], config) if t.number == number)
    for gate in gates:
        task = ledger._approve(task, gate, answer, 'owner', None)
    if pr:
        ledger.record_artifacts(task, {'pr': pr})
    return {'action': 'adopt', 'item': item, 'issue': f'{repo}#{number}', 'step': step, 'hold': hold}
