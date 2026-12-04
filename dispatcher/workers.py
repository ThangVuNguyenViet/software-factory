"""The Orca seam: the only module that runs `orca`. This ticket starts workers; resume, run-use and warm rules come later."""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

from .ledger import Task, WorkerRef


class OrcaError(Exception):
    pass


def brief(task: Task, role: str, step: str, answers: str = '') -> str:
    return (f'Task {task.id}: {task.title}\nStep: {step}. Role: {role}.\n'
            f'Read the issue first: gh issue view {task.number} -R {task.repo}\n'
            f'Owner approvals so far: {", ".join(sorted(task.approvals)) or "none"}.\n{answers}')


def start(task: Task, role: str, step: str, agent: str, machine: str, run, state: Path) -> WorkerRef:
    briefs = Path(state) / 'briefs'
    briefs.mkdir(parents=True, exist_ok=True)
    file = briefs / f'{task.repo.replace("/", "__")}-{task.number}-{role}.md'
    file.write_text(brief(task, role, step))
    cmd = ['orca', 'orchestration', 'worker-start', '--spec-file', str(file), '--agent', agent, '--worktree', 'new-top-level',
           '--name', f'{task.repo.split("/")[1]}-{task.number}-{role}', '--repo', f'name:{task.repo.split("/")[1]}',
           '--task-title', task.title[:80], '--json']
    if machine != 'local':
        cmd += ['--on', machine]    # the VM's own Orca; never --item, which is a Mac item number (ADR 0002)
    if run:
        cmd += ['--run', run]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise OrcaError(f'{" ".join(cmd)}: {done.stderr.strip()}')
    ctx = re.search(r'ctx_[0-9a-f]+', done.stdout)
    if not ctx:
        raise OrcaError(f'worker-start printed no dispatch id: {done.stdout.strip()[:200]}')
    run_id = re.search(r'run_[0-9a-f]+', done.stdout)
    return WorkerRef(dispatch=ctx.group(0), run=run_id.group(0) if run_id else run, machine=machine, role=role, step=step)


def send(ref: WorkerRef, subject: str, body_file: Path) -> None:
    """Send the worker a message (the reasons its report was bounced). Resume rules (run-use, warm) come with the resume ticket."""
    cmd = ['orca', 'orchestration', 'send', '--to', f'dispatch:{ref.dispatch}', '--subject', subject, '--body-file', str(body_file)]
    if ref.run:
        cmd += ['--run', ref.run]
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise OrcaError(f'{" ".join(cmd)}: {done.stderr.strip()}')
