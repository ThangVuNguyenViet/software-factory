"""The Orca seam: the only module that runs `orca`. Starts workers in the machine's long-lived dispatcher Run, resumes them (run-use
before every send, ADR 0004), decides resume or fresh (ADR 0014; the primary thread always resumes, ADR 0019) and reads a stuck
worker's screen."""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

from .ledger import Task, WorkerRef


class OrcaError(Exception):
    pass


LOG_STATE = None        # the dispatcher's state dir (bin/dispatch sets it): every wake-up is logged there (dispatcher/gate.py)


def _wake(kind: str, task_id, **row) -> None:
    if LOG_STATE is not None:
        from . import gate
        gate.log(LOG_STATE, kind, task=task_id, **row)


PRIMARY_BRIEF = ('You are this task\'s primary thread (ADR 0019): you run the design session, the build, the fixes and the review '
                 'page, in that order, and the owner may open this session any time.\n'
                 'The design session is batch-grill-me\'s browser mode (ADR 0020, 0021, 0022): grill on a grill-with-ui page in wait '
                 'mode (this harness has no Monitor), then Visualize, then a last round that shows the design doc and asks Approve '
                 'spec / Change / Hold. Every task is grilled (ADR 0013): a small one is one round, and you never ask whether to skip the grill. '
                 'As soon as round 1 is on the page, run `bin/dispatch grill-ready <task> --url <url> --session <the grill-with-ui session folder>`: '
                 'that opens the page in the owner\'s Chrome (through a tunnel from brother-vm). Never wait for the last round to call him. '
                 'When the owner approves the spec on the last round, run `bin/dispatch approve <task> grill --answer "Approve spec"`; it is '
                 'refused until that round is on the page, and it records the grill, prototype and spec approvals at once.\n'
                 'Ask the owner on the page, never by mail: nobody reads the loop terminal\'s mail, and a question sent there reaches the owner late as a card.\n'
                 'Research and the independent review are your children (a subagent or a child worker), never separate tasks.\n'
                 'Later steps arrive here as messages from the dispatcher.\n')


RETRO_BRIEF = ('You are the retro worker for this merged task (#561). Run the `retro` skill on it: read the issue and its comments, '
               'the PR and its reviews, the primary thread\'s Pi session and the logs, in that order, and look for what made the work '
               'slow or wrong.\nThe output is one PR against software-factory\'s own instructions (skills, AGENTS blocks, steps YAML, '
               'worker brief templates) that fixes the cause. Open it ready, never as a draft, and say "Closes" nothing: the owner merges as '
               'usual, and a docs-only PR merges by itself (ADR 0018). If nothing in the session calls for a change, say so in worker_done '
               'and open no PR. You start no helpers, and no retro is ever run on a retro.\n')


def session_dir(cwd: str) -> Path:
    """Pi keeps a session under ~/.pi/agent/sessions/--<cwd with / as ->--/ (one .jsonl per session)."""
    return Path.home() / '.pi' / 'agent' / 'sessions' / f'--{cwd.strip("/").replace("/", "-")}--'


def session_hint(task: Task) -> str:
    """Where the primary thread's session is: the newest file when this Mac can see it, else the directory and how to find it."""
    ref = task.primary
    if ref is None or ref.dispatch == 'pending':
        return 'The task has no primary thread; read the issue and the PR only.'
    where = f'on {ref.machine}' if ref.machine != 'local' else 'on this Mac'
    try:
        d = json.loads(_orca(['orchestration', 'worker-show', '--dispatch', ref.dispatch, '--json', *_env(ref.machine)]))
        d = d.get('result', d)
        cwd = d.get('cwd') or d.get('worktreePath') or d.get('worktree') or ''
    except (OrcaError, ValueError, AttributeError):
        cwd = ''
    if cwd:
        folder = session_dir(cwd)
        newest = max(folder.glob('*.jsonl'), key=lambda f: f.stat().st_mtime, default=None) if ref.machine == 'local' and folder.is_dir() else None
        return f'Primary thread session ({ref.dispatch}, {where}): {newest or str(folder) + "/ (newest .jsonl)"}\n'
    return (f'Primary thread session: dispatch {ref.dispatch} {where}; its worktree is in `orca orchestration worker-show --dispatch '
            f'{ref.dispatch} --json`, and its Pi session is the newest .jsonl in ~/.pi/agent/sessions/--<worktree path, / as ->--/.\n')


def retro_brief(task: Task, why: str = '') -> str:
    pr = task.artifacts.get('pr')
    return (f'Task {task.id}: {task.title}\nStep: retro. Role: retro.\n'
            f'Why this task: {why or "picked for a retro"}.\n'
            f'Issue: gh issue view {task.number} -R {task.repo}\n'
            f'PR: #{pr}: gh pr view {pr} -R {task.repo} --comments\n'
            f'{session_hint(task)}{RETRO_BRIEF}')


def cold_brief(task: Task, step: str) -> str:
    """ADR 0023: the previous primary thread is gone. Everything this one knows comes from the issue, its state comments, the PR and git."""
    last = task.states[-1]['text'] if task.states else 'none was written; read the issue comments for the owner\'s answers.'
    pr = task.artifacts.get('pr')
    return ('The previous primary thread is gone. You replace it and know nothing it knew except what is on the issue, its state '
            'comments, the PR and git (no session file).\n'
            f'Read first: gh issue view {task.number} -R {task.repo} --comments\n'
            f'The latest state comment:\n{last}\n'
            f'The PR: {pr or "none yet"}\n'
            'Git: check out the PR branch and read git log and git status before you change anything.\n')


VERIFY_BRIEF = ('When verify fails, run `bin/dispatch verify-failed <task> --why "<what failed>"` before you report, so the dispatcher counts '
                'the round and sends the task back to build (after the cap it asks the owner).\n')


def verifier_line(role: str) -> str:
    return VERIFY_BRIEF if role == 'verifier' else ''


DESIGN_BRIEF = ('Screens: when the PR changes UI files (ship.json ui.globs, else the default globs in dispatcher/ui.py; the dispatcher reads '
                'the PR, not a label), load the repo\'s DESIGN.md when it has one and the impeccable skill, prove the screens with the '
                'design-os-designer skill (build.mjs, validate.mjs = the ui gate, look.mjs at 375, 768 and 1440 px), then run '
                '`bin/dispatch design-check <task> --evidence <evidence folder>`; worker-done refuses a UI PR without it, and a UI PR '
                'with no approved prototype goes back to the prototype step.\n')


REVIEW_PAGE_BRIEF = ('The review page is always built (the review-artifact skill, `bin/ship review-page review`) for a PR that is not '
                     'docs-only; `bin/dispatch worker-done` refuses a build without it. "Review: none" means no critic, never no page.\n')


def with_task_id(task: Task, text: str) -> str:
    """Every `bin/dispatch` command in a brief names this task. A worker given `<task>` twice ran worker-done with the PR number
    as the task (#2 for issue #1) and its report was lost (acceptance test, 4 Dec 2026)."""
    for slot in ('<owner/repo>#<n>', '<owner/repo#n>', '<task>'):
        text = text.replace(slot, task.id)
    return text + (f'The task id for every `bin/dispatch` command is {task.id} (the issue, never the PR number). When the PR is up: '
                   f'`bin/dispatch worker-done {task.id} --role build --pr <PR number> --review-page <page path>`.\n')


def brief(task: Task, role: str, step: str, answers: str = '', cold: bool = False) -> str:
    if role == 'retro':
        return retro_brief(task, answers)
    return with_task_id(task, f'{PRIMARY_BRIEF + cold_brief(task, step) if cold else ""}'
            f'{STATE_BRIEF}{ASK_BRIEF}{WAIT_BRIEF}{REVIEW_PAGE_BRIEF if role == "build" else ""}{DESIGN_BRIEF if role in ("build", "grill") else ""}{verifier_line(role)}'
            f'Task {task.id}: {task.title}\nStep: {step}. Role: {role}.\n'
            f'Read the issue first: gh issue view {task.number} -R {task.repo}\n'
            f'Owner approvals so far: {", ".join(sorted(task.approvals)) or "none"}.\n'
            f'{PRIMARY_BRIEF if role == "grill" and not cold else ""}{answers}')


WAIT_BRIEF = ('Before you end a turn to wait on a long run (a test suite or build in bg_run), send one status first: `orca orchestration send '
              '--type status --subject "Waiting: <what runs>" --body "<what you do when it ends>"`; then end your turn. Without it the '
              'dispatcher reads the ended turn as a stopped worker.\n')


STATE_BRIEF = ('At every owner gate and at worker_done, write the state comment on the issue (ADR 0023): `bin/dispatch state <task> --at '
               '<gate or worker-done> --decided "<the owner\'s words>" --done "<PR, head, page>" --next "<what happens next>" '
               '[--notes "<what a new session must know>"]`. Nothing a later step needs may live only in this session.\n')


PROTOTYPE_MSG = ('The task has screens and no approved prototype, so the prototype comes before the build. Build it as if real in the app '
                 '(impeccable, the repo\'s DESIGN.md), show it on a grill-with-ui page (its Visualize step), then run `bin/dispatch '
                 'worker-done <task> --role prototype --preview <that page url>`. The owner gets it in Chrome with Go / Change; the build '
                 'step comes to you after Go.\n')


CRITIC_NUDGE = ('Verify waits on your critic decision and none is recorded for your PR. Judge your own diff by size and risk, then run '
                '~/Workspace/software-factory/bin/critic-decide --pr {repo}#{pr} --decision big|small --why "<size and risk>".\n')

CRITIC_CHILD = ('Your critic decision was big, so the PR gets one independent review, and you run it (ADR 0019: one primary thread per '
                'task; no separate verify session). Start the critic as your child: a fresh subagent or child worker with no history of '
                'this work, on the frozen head of PR {repo}#{pr}, using the review skill. Fix every Must-Fix it finds in this same session, '
                'push, rebuild the review page, then run `bin/dispatch worker-done {repo}#{n} --role verifier`. When the critic finds a '
                'problem you cannot fix, run `bin/dispatch verify-failed {repo}#{n} --why "<what failed>"`.\n')

ASK_BRIEF = ('A question for the owner is never an Orca ask or a Needs-you card: run `bin/dispatch ask <task> --question "<one line ending in ?>" '
             '--options "<recommended> (recommended) | <what it leads to>,<choice> | <what it leads to>" --context "<what is being decided and why now, what you found>" [--visual <html file>] --worker <your dispatch id>` (comma-separated, recommended first). Never ask without context; show it as a picture (a prototype, an archify graph) when one fits, else in words. It opens a page '
             'in his Chrome and his answer comes back to you as a message; end your turn and wait for it. `orca orchestration ask` is for agent-to-agent questions only.\n')


def changed(task: Task, step: str) -> str:
    """The one thing that changed, named for a warm thread (owner, 5 Dec 2026: a wake-up carries only what changed)."""
    pr = task.artifacts.get('pr')
    if step == 'critic-decide':
        return f'PR #{pr} is up at head {(getattr(task, "head", None) or "?")[:8]} and no critic decision is recorded for it'
    if step.startswith('verify:'):
        return f'PR #{pr} head is {(getattr(task, "head", None) or "?")[:8]} (patch {step[7:]}), not verified yet, and your critic decision was big'
    move = getattr(task, 'last_move', ())
    src, to, note = (tuple(move) + ('', '', ''))[:3] if move else ('', '', '')
    if to == step and src in ('verify',) and note:
        return f'verify sent it back to {step}: {note}'
    if to == step and src == 'merge-gate':
        return f'the owner sent it back from the review page: {note or "see the issue"}'
    if to == step and note.startswith('the PR changes UI files'):
        return note
    if step == 'build':
        got = [g for g in ('grill', 'prototype') if g in task.approvals]
        return f'the owner approved the {" and the ".join("spec" if g == "grill" else g for g in got) or "spec"}'
    if to == step and note:
        return f'{src} -> {step}: {note}'
    return f'the task reached step {step}'


STEP_TODO = {
    'build': 'Build the approved spec into one PR on this thread (`/implement`, `/tdd` where it can), then run critic-decide and build the review page.',
    'prototype': None,
}


def _message(task: Task, step: str, role: str) -> str:
    """A warm thread gets what changed and what to do, never the whole brief again (only a cold thread gets the ledger brief)."""
    head = f'Task {task.id}: {changed(task, step)}.\n'
    if step == 'critic-decide':
        return head + CRITIC_NUDGE.format(repo=task.repo, pr=task.artifacts.get('pr', '<n>'))
    if step == 'prototype':
        return head + PROTOTYPE_MSG
    if step.startswith('verify:'):
        return head + CRITIC_CHILD.format(repo=task.repo, pr=task.artifacts.get('pr', '<n>'), n=task.number)
    todo = STEP_TODO.get(step) or f'Do the {role} step; the owner\'s answers are on the issue (gh issue view {task.number} -R {task.repo}).'
    return head + todo + '\n' + (REVIEW_PAGE_BRIEF + DESIGN_BRIEF if role == 'build' and 'build' not in _told(task) else '') + verifier_line(role)


def _told(task: Task) -> tuple:
    return tuple(s for w in getattr(task, 'workers', ()) for s in w.sent)


def message(task: Task, step: str, role: str) -> str:
    return with_task_id(task, _message(task, step, role))


NEEDS_CALLER = {'send', 'worker-start', 'run-use', 'reply'}


def _caller(cmd) -> list:
    """Orca names the caller of send, worker-start and run-use from the live session (ORCA_AGENT_SESSION_ID or ORCA_TERMINAL_HANDLE).
    The 10-minute tick runs from launchd with neither, and every one of those commands failed with no_active_sender_terminal
    (acceptance test, 4 Dec 2026), so it speaks as GOD's bot (DISPATCH_ORCA_FROM, default bot:GOD): workers' reports reach GOD's chat."""
    if len(cmd) < 2 or cmd[0] != 'orchestration' or cmd[1] not in NEEDS_CALLER or '--from' in cmd:
        return []
    if os.environ.get('ORCA_AGENT_SESSION_ID') or os.environ.get('ORCA_TERMINAL_HANDLE'):
        return []
    return ['--from', os.environ.get('DISPATCH_ORCA_FROM', 'bot:GOD')]


def _orca(cmd, machine: str = 'local') -> str:
    full = ['orca', *cmd, *_caller(cmd)]
    done = subprocess.run(full, capture_output=True, text=True, check=False)
    if done.returncode:
        raise OrcaError(f'{" ".join(full)}: {(done.stderr or done.stdout).strip()}')
    return done.stdout


def _env(machine: str) -> list:
    return [] if machine == 'local' else ['--environment', machine]


def _send(machine: str, run, args: list) -> None:
    """Bind the Run, then send (ADR 0004). On the Mac that is run-use + send. A VM worker is reached with `send --on <machine>`, which
    runs on the VM's Orca under the VM's caller: run-use --environment is refused there (session_caller_host_boundary) and
    send --environment is refused as agent_server_route_refused (acceptance test, 4 Dec 2026), so the Run goes with --run."""
    if machine == 'local':
        if run:
            _orca(['orchestration', 'run-use', '--id', run])
        _orca(['orchestration', 'send', *args, *(['--run', run] if run else [])])
    else:
        _orca(['orchestration', 'send', '--on', machine, *args, *(['--run', run] if run else [])])


def start(task: Task, role: str, step: str, worker, machine: str, run, state: Path, cold: bool = False, why: str = '') -> WorkerRef:
    briefs = Path(state) / 'briefs'
    briefs.mkdir(parents=True, exist_ok=True)
    file = briefs / f'{task.repo.replace("/", "__")}-{task.number}-{role}.md'
    file.write_text(brief(task, role, step, answers=why, cold=cold))
    cmd = ['orchestration', 'worker-start', '--spec-file', str(file), '--agent', worker.agent, '--worktree', 'new-top-level',
           '--name', f'{task.repo.split("/")[1]}-{task.number}-{role}', '--repo', f'name:{task.repo.split("/")[1]}',
           '--task-title', task.title[:80], '--json']
    if worker.model:
        cmd += ['--model', worker.model]
        if worker.effort:
            cmd += ['--effort', worker.effort]
    if machine != 'local':
        cmd += ['--on', machine]    # the VM's own Orca; never --item, which is a Mac item number (ADR 0002)
    if run:
        cmd += ['--run', run]
    if run and machine == 'local':
        _orca(['orchestration', 'run-use', '--id', run])    # the Run first, every time (ADR 0004): else consumer_fenced (#618)
    out = _orca(cmd)
    ctx = re.search(r'ctx_[0-9a-f]+', out)
    if not ctx:
        raise OrcaError(f'worker-start printed no dispatch id: {out.strip()[:200]}')
    _wake('start', task.id, role=role, step=step, why='cold' if cold else (why or 'new'))
    run_id = re.search(r'run_[0-9a-f]+', out)
    return WorkerRef(dispatch=ctx.group(0), run=run_id.group(0) if run_id else run, machine=machine, role=role, step=step, sent=(step,))


@dataclass(frozen=True)
class Status:
    """What `orca orchestration worker-show --json` says about one worker. Fields Orca does not give stay None."""
    live: bool
    stage: str
    run: Optional[str]
    terminal: Optional[str]
    finished_at: Optional[float]      # epoch seconds
    context_tokens: Optional[int]
    workspace: Optional[str] = None   # '<repo-id>::<path>' or 'folder:<id>'

    @property
    def awaiting_agent(self) -> bool:
        return self.stage == 'awaiting_agent'


def _epoch(value) -> Optional[float]:
    if value in (None, ''):
        return None
    if isinstance(value, (int, float)):
        return value / 1000 if value > 1e12 else float(value)
    try:
        return datetime.fromisoformat(str(value).replace('Z', '+00:00')).timestamp()
    except ValueError:
        return None


def status(ref: WorkerRef) -> Status:
    """The worker's state. Each message to a settled worker is a follow-up dispatch, and the old id reads settled and unverifiable,
    so the newest dispatch in the handedOnTo chain is the one that says whether the session is warm (acceptance test, 4 Dec 2026:
    a warm primary thread looked cold and the build step started a new session)."""
    dispatch, d = ref.dispatch, {}
    for _ in range(20):
        out = _orca(['orchestration', 'worker-show', '--dispatch', dispatch, '--json', *_env(ref.machine)])
        try:
            data = json.loads(out)
        except ValueError:
            raise OrcaError(f'worker-show for {dispatch} printed no JSON: {out.strip()[:200]}')
        d = data.get('result', data)
        nxt = d.get('handedOnTo') if isinstance(d, dict) else None
        if not nxt or nxt == dispatch:
            break
        dispatch = nxt
    tokens = d.get('contextTokens')
    return Status(live=d.get('liveness') == 'live', stage=d.get('stage') or '', run=d.get('runId'), terminal=d.get('terminal'),
                  finished_at=_epoch(d.get('finishedAt') or d.get('settledAt')),
                  context_tokens=tokens if isinstance(tokens, int) else None, workspace=d.get('workspace'))


GONE = re.compile(r'not found|no such|unknown|does not exist|consumer_fenced|fenced|gone', re.I)


def status_or_gone(ref: WorkerRef) -> Status:
    """status(), except that a worker Orca no longer knows (deleted, fenced) reads as gone, which sends the primary thread to a fresh
    session (ADR 0023). Any other Orca error still stops the tick."""
    try:
        return status(ref)
    except OrcaError as err:
        if GONE.search(str(err)):
            return Status(live=False, stage='gone', run=ref.run, terminal=None, finished_at=0.0, context_tokens=None)
        raise


def warm(st: Status, now: float, warm_minutes: int, small_tokens: int) -> bool:
    """ADR 0014: live, or finished less than `warm_minutes` ago, or context under `small_tokens`. Unknown values never count as warm."""
    if st.live:
        return True
    if st.finished_at is not None and now - st.finished_at < warm_minutes * 60:
        return True
    return st.context_tokens is not None and st.context_tokens < small_tokens


def choose(task: Task, ref: WorkerRef, st: Status, now: float, warm_minutes: int, small_tokens: int) -> str:
    """'resume' or 'fresh'. The primary thread is always resumed, warm or cold, and replaced only when Orca says it is gone (ADR 0019;
    owner, 5 Dec 2026: "a bunch of sessions" per task came from the old 1 h / 50k rule still applied to it). The fresh session is briefed
    from the issue, its state comments, the PR and git (ADR 0023). Other workers keep the warm rule of ADR 0014."""
    if ref == task.primary:
        return 'fresh' if st.stage == 'gone' else 'resume'
    if warm(st, now, warm_minutes, small_tokens):
        return 'resume'
    return 'fresh'


def resume(task: Task, ref: WorkerRef, step: str, role: str, st: Status, state: Path) -> None:
    """Bind this caller to the worker's Run, then send. The Run comes first, every time (ADR 0004): a send from a caller bound to
    another Run is refused as consumer_fenced."""
    run = ref.run or st.run
    if not run:
        raise OrcaError(f'{ref.dispatch} has no Run to bind')
    msgs = Path(state) / 'briefs'
    msgs.mkdir(parents=True, exist_ok=True)
    file = msgs / f'{task.repo.replace("/", "__")}-{task.number}-{ref.role}-{step}-message.md'
    file.write_text(message(task, step, role))
    _send(ref.machine, run, ['--to', f'dispatch:{ref.dispatch}', '--subject', f'{task.id}: step {step}',
                             '--body-file', str(file), '--type', 'dispatch'])
    _wake('resume', task.id, role=role, step=step, why=changed(task, step)[:200])


PROMPTS = re.compile(r'trust|sign[ -]?in|log[ -]?in|authenticat|permission|allow|approve|\(y/n\)|\[y/n\]|press enter|'
                     r'^\s*[❯>]\s*\d\.|^\s*\d\.\s+(yes|no)\b|select', re.I | re.M)


def stuck_prompt(ref: WorkerRef, st: Status) -> Optional[str]:
    """The prompt text when a not-ready worker's screen shows one (trust, sign-in, permission, a menu), else None."""
    if not st.terminal:
        return None
    out = _orca(['terminal', 'read', '--terminal', st.terminal, '--screen', *_env(ref.machine)])
    lines = [l for l in out.splitlines() if l.strip()]
    return '\n'.join(lines[-8:]) if PROMPTS.search(out) else None


def send(ref: WorkerRef, subject: str, body_file: Path, task_id=None) -> None:
    """Send the worker a message (the reasons its report was bounced): bind its Run first, every time (ADR 0004)."""
    _send(ref.machine, ref.run, ['--to', f'dispatch:{ref.dispatch}', '--subject', subject, '--body-file', str(body_file)])
    _wake('send', task_id, why=subject[:200])


def reply(message_id: str, text: str) -> None:
    """Answer a worker's `orchestration ask` with the owner's answer (the id of its mail)."""
    _orca(['orchestration', 'reply', '--id', str(message_id), '--body', text])


def open_thread(ref: WorkerRef) -> None:
    """Bring the worker's terminal to the front in Orca (the review page's link to the worker that built the PR)."""
    st = status(ref)
    if not st.terminal:
        raise OrcaError('The worker has no open terminal.')
    try:
        _orca(['terminal', 'switch', '--terminal', st.terminal, *_env(ref.machine)])
    except OrcaError:
        # a chat worker (structworker_...) is not a terminal (owner, 5 Dec 2026: Open in Orca did nothing): open its worktree, where its chat is
        where = st.workspace or ''
        path = where.split('::', 1)[1] if '::' in where else ''
        if not path:
            raise
        _orca(['worktree', 'activate', '--worktree', f'path:{path}', *_env(ref.machine)])
    bring_orca_forward()


def bring_orca_forward() -> None:
    """Orca has no deep link to a terminal (#604): `terminal switch` picks the tab, `open -a Orca` raises the window. Never fatal."""
    if sys.platform == 'darwin':
        subprocess.run(['open', '-a', 'Orca'], capture_output=True, check=False)
