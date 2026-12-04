"""The task ledger on GitHub issues (ADR 0002): labels step:<name>, approved:<gate>, ui; workers and artifacts in one comment block.
The tracker is the truth; nothing here is cached between ticks. The only writer of step labels is move()."""
from __future__ import annotations

import json
import re
import subprocess
import time
from dataclasses import dataclass, field, replace
from typing import Optional, Tuple

from . import steps as stepmod

WORKERS_MARK = '<!-- dispatch:workers -->'


class GateRefused(Exception):
    """A move that would pass an owner gate without approved:<gate>, or is not an edge of the step graph."""


class GhError(Exception):
    pass


@dataclass(frozen=True)
class WorkerRef:
    dispatch: str
    run: Optional[str]
    machine: str
    role: str
    step: str
    patch_id: Optional[str] = None    # the PR patch a verifier was started on (ADR 0005)
    done: bool = False                # its worker_done arrived


@dataclass(frozen=True)
class Task:
    id: str                       # "<owner>/<repo>#<issue>"
    repo: str
    number: int
    title: str
    body: str
    step: str                     # label step:<name>
    ui: bool
    approvals: frozenset          # labels approved:<gate>
    workers: Tuple[WorkerRef, ...] = ()
    artifacts: dict = field(default_factory=dict)   # pr, preview-link, review-page
    workers_comment: Optional[int] = None
    step_labels: Tuple[str, ...] = ()
    # read from the PR by the tick, never stored
    head: Optional[str] = None
    patch: Optional[str] = None
    critic: Optional[str] = None          # 'big' | 'small' from bin/critic-decide
    docs_only: bool = False


def gh(*args) -> str:
    done = subprocess.run(['gh', *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise GhError(f'gh {" ".join(args)}: {done.stderr.strip()}')
    return done.stdout


def parse_block(comments) -> Tuple[tuple, dict, Optional[int]]:
    for c in comments:
        if WORKERS_MARK in c.get('body', ''):
            m = re.search(r'```json\n(.*?)\n```', c['body'], re.S)
            data = json.loads(m.group(1)) if m else {}
            cid = re.search(r'issuecomment-(\d+)', c.get('url', ''))
            workers = tuple(WorkerRef(**w) for w in data.get('workers', []))
            return workers, data.get('artifacts', {}), int(cid.group(1)) if cid else None
    return (), {}, None


def parse_task(repo: str, issue: dict) -> Optional[Task]:
    labels = [l['name'] for l in issue.get('labels', [])]
    steps = tuple(l[5:] for l in labels if l.startswith('step:'))
    if not steps:
        return None
    workers, artifacts, cid = parse_block(issue.get('comments', []))
    return Task(id=f'{repo}#{issue["number"]}', repo=repo, number=issue['number'], title=issue.get('title', ''),
                body=issue.get('body') or '', step=steps[0], ui='ui' in labels, workers=workers, artifacts=artifacts,
                approvals=frozenset(l[9:] for l in labels if l.startswith('approved:')), workers_comment=cid, step_labels=steps)


def load(repos) -> list:
    tasks = []
    for repo in repos:
        out = gh('issue', 'list', '-R', repo, '--state', 'open', '--limit', '200', '--json', 'number,title,body,labels,comments')
        tasks += [t for t in (parse_task(repo, i) for i in json.loads(out or '[]')) if t]
    return tasks


def ensure_label(repo: str, name: str):
    gh('label', 'create', name, '-R', repo, '--force')


def move(task: Task, to: str, note: str, config: stepmod.Config) -> Task:
    """Move a task to `to`. Refuses past an owner gate without approved:<gate>, and anything that is not an edge of the graph."""
    step = config.step(task.step)
    if step is None:
        raise GateRefused(f'{task.id} is at unknown step "{task.step}"')
    if to not in stepmod.allowed_moves(config, step, task.ui):
        raise GateRefused(f'{task.id}: {task.step} -> {to} is not a step of the graph')
    if step.kind == 'owner-gate' and to == stepmod.resolve_next(config, step, task.ui) and step.gate not in task.approvals:
        raise GateRefused(f'{task.id}: {task.step} -> {to} needs approved:{step.gate}')
    return _relabel(task, to, note)


def revert(task: Task, to: str, note: str) -> Task:
    """Put a task back at an earlier step (a label set outside the dispatcher). Never forward, so it needs no approval."""
    return _relabel(task, to, note)


def _relabel(task: Task, to: str, note: str) -> Task:
    ensure_label(task.repo, f'step:{to}')
    args = ['issue', 'edit', str(task.number), '-R', task.repo, '--add-label', f'step:{to}']
    for old in task.step_labels or (task.step,):
        if old != to:
            args += ['--remove-label', f'step:{old}']
    gh(*args)
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', f'dispatch: {task.step} -> {to}: {note}')
    return replace(task, step=to, step_labels=(to,))


def record_approval(task: Task, gate: str, answer: str, by: str, config: stepmod.Config, today: Optional[str] = None) -> Task:
    step = config.step(task.step)
    if step is None or step.kind != 'owner-gate' or step.gate != gate:
        raise GateRefused(f'{task.id} is at {task.step}, not at the {gate} gate')
    ensure_label(task.repo, f'approved:{gate}')
    gh('issue', 'edit', str(task.number), '-R', task.repo, '--add-label', f'approved:{gate}')
    quoted = '\n'.join('> ' + line for line in answer.splitlines() or [''])
    gh('issue', 'comment', str(task.number), '-R', task.repo, '--body',
       f'Approved {gate} by {by} on {today or time.strftime("%Y-%m-%d")}:\n\n{quoted}')
    return replace(task, approvals=task.approvals | {gate})


def _write_block(task: Task):
    body = (WORKERS_MARK + '\n```json\n' + json.dumps({'workers': [w.__dict__ for w in task.workers], 'artifacts': task.artifacts},
                                                      indent=1) + '\n```')
    if task.workers_comment:
        gh('api', '-X', 'PATCH', f'repos/{task.repo}/issues/comments/{task.workers_comment}', '-f', f'body={body}')
    else:
        gh('issue', 'comment', str(task.number), '-R', task.repo, '--body', body)


def record_worker(task: Task, ref: WorkerRef) -> Task:
    task = replace(task, workers=task.workers + (ref,))
    _write_block(task)
    return task


def record_artifacts(task: Task, artifacts: dict, done_role: Optional[str] = None) -> Task:
    """Merge artifacts (pr, review-page, ...) into the block; a None value removes one. done_role marks that role's newest worker done."""
    merged = {**task.artifacts, **artifacts}
    workers = list(task.workers)
    if done_role:
        for i in range(len(workers) - 1, -1, -1):
            if workers[i].role == done_role:
                workers[i] = replace(workers[i], done=True)
                break
    task = replace(task, artifacts={k: v for k, v in merged.items() if v is not None}, workers=tuple(workers))
    _write_block(task)
    return task


def require_merge_allowed(task: Task, docs_only: bool):
    """No merge without approved:merge, except a docs-only PR (ADR 0018)."""
    if not docs_only and 'merge' not in task.approvals:
        raise GateRefused(f'{task.id}: no merge without approved:merge')


def finish(task: Task, note: str) -> Task:
    """After a merge: label step:done and close the issue. Callers have run require_merge_allowed."""
    task = _relabel(task, 'done', note)
    gh('issue', 'close', str(task.number), '-R', task.repo)
    return task


def missing_gate_step(task: Task, config: stepmod.Config) -> Optional[str]:
    """The earliest owner-gate step whose approval a task past it lacks (a step label set by hand), else None."""
    for s in stepmod.gates_before(config, task.step, task.ui):
        if s.gate not in task.approvals:
            return s.name
    return None
