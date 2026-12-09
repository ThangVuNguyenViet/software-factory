"""`dispatch tick --dry-run` (ticket #524): the tick reads everything and writes nothing. Every write the dispatcher can make (a gh
edit or comment, a worker start, a message to a worker, a merge, a page copy, a browser open) is replaced by a line in
<state>/dry-run.log ("would": the command) and the tick goes on as if it had worked. The log sits beside queue.mjs's own and is what
the owner reads after one day to see if the two disagree. Reads (issue list, pr view, worker-show, terminal read) still run."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from . import focus, ledger, merge, pages, prs, replacement, reviewsession, workers

LOG: Optional[Path] = None
READS = {('issue', 'list'), ('issue', 'view'), ('pr', 'view'), ('pr', 'diff'), ('pr', 'list'), ('pr', 'checks')}


def active() -> bool:
    return LOG is not None


def write(**fields) -> None:
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a') as out:
        out.write(json.dumps({'at': time.strftime('%Y-%m-%dT%H:%M:%S'), **fields}) + '\n')


def would(text: str) -> None:
    write(would=text)


def enable(log: Path) -> None:
    """Turn the writes into log lines for the rest of this process."""
    global LOG
    LOG = Path(log)
    real_gh = ledger.gh

    def gh(*args):
        if tuple(args[:2]) in READS or (args[:1] == ('api',) and '-X' not in args):
            return real_gh(*args)
        would('gh ' + ' '.join(args))
        return ''

    ledger.gh = gh
    prs.gh = gh

    def start(task, role, step, agent, machine, run, state, cold=False, why='', where=None, retry_of=None):
        place = f' worktree=path:{where}' if where else ''
        retry = f' --task {retry_of[0]} --retry-of {retry_of[1]}' if retry_of else ''
        would(f'orca orchestration worker-start {task.id} role={role} step={step} on={machine}{place}{retry}')
        return ledger.WorkerRef(dispatch='ctx_dryrun', run=run, machine=machine, role=role, step=step, sent=(step,))

    workers.start = start
    # a replacement's writes (dispatcher/replacement.py): stop, save (commit + push), remove and create; IO.read stays a read
    replacement.IO.stop = lambda self, ref: would(f'orca orchestration worker-stop {ref.dispatch}')
    replacement.IO.save = lambda self, machine, path, name: (would(f'commit and push {machine}:{path}') or {'branch': None, 'wip': None})
    replacement.IO.remove = lambda self, machine, path: would(f'orca worktree rm --worktree path:{path} on {machine}')
    replacement.IO.create = lambda self, machine, repo, name, branch: (would(f'orca worktree create --name {name} --branch {branch} on {machine}')
                                                                       or f'/dry-run/{name}')
    workers.resume = lambda task, ref, step, role, st, state: would(f'orca orchestration send {task.id} to {ref.dispatch} step={step}')
    workers.send = lambda ref, subject, body_file: would(f'orca orchestration send to {ref.dispatch}: {subject}')
    merge.run = lambda repo, number, screens=False: ((screens and would(f'ui_baseline.py promote --repo {repo} --pr {number}')) or
                                                     would(' '.join(merge.command(repo, number))) or {'head': None, 'note': None})
    pages.fetch = lambda repo, number, remote, host=pages.VM_HOST: (would(f'rsync {host}:{remote}') or str(pages.mac_path(repo, number)))
    focus.focus = lambda state, task, kind, url, remote=None: (would(f'open {url}') or None)
    focus.close = lambda state, task, host=focus.VM_HOST: (would(f'close tunnel for {task.id}') or False)
    reviewsession.ensure = lambda state, task, page, head, hook, prepare=None: (would(f'serve {page}') or 'http://localhost:0/')
    reviewsession.stop = lambda state, task: (would(f'stop review server for {task.id}') or False)
