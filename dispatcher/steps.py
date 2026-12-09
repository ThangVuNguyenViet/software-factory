"""The step machine: the graph from dispatcher.yaml, load-time validation, and next_action (a pure function of a Task)."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import yaml

from . import fmt, selfrun

DESIGN_ROLES = ('grill', 'prototype')     # the design session's roles (ADR 0024)
SELF_GRILL = 'self-grill'      # the message that tells a software-factory design session to answer its own grill (owner, 8 Dec 2026)

GATES = ('grill', 'prototype', 'merge')          # the three owner gates (ADR 0001)
REQUIRES = ('issue-spec', 'pr', 'preview-link', 'review-page', 'grill-page')
KINDS = ('worker', 'owner-gate')
KEYS = {'name', 'kind', 'role', 'gate', 'when', 'requires', 'next', 'rework', 'on_fail', 'max_rounds', 'escalate_to'}
ROOT = Path(__file__).resolve().parent.parent
LEGACY_CONFIG = ROOT / 'dispatcher.yaml'
FACTORY_CONFIG = ROOT / 'factory.yaml'     # sf#598: when present it is the one file; dispatcher.yaml is the fallback until PR 3 deletes it
DEFAULT_CONFIG = LEGACY_CONFIG


def default_config_path() -> Path:
    return FACTORY_CONFIG if FACTORY_CONFIG.exists() else LEGACY_CONFIG


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Step:
    name: str
    kind: str
    next: str
    role: Optional[str] = None
    gate: Optional[str] = None
    when: Optional[str] = None
    requires: Tuple[str, ...] = ()
    rework: Optional[str] = None
    on_fail: Optional[str] = None
    max_rounds: Optional[int] = None
    escalate_to: Optional[str] = None


@dataclass(frozen=True)
class Machine:
    run: Optional[str] = None       # the dispatcher Run for this machine (run_...)
    max_workers: Optional[int] = None    # no worker-count cap; the spawn gate (RAM, CPU, disk) decides (owner, 6 Dec 2026)
    gate: Optional[str] = None      # spawn gate script; default $GOD_SPAWN_GATE or libexec/spawn-gate.sh
    wt_cap: Tuple[str, ...] = ()    # repo checkouts on this machine that `wt-cap` cleans each tick (merged, pushed, clean worktrees only)
    host: Optional[str] = None      # its hostname (`hostname`, short): how a command running there knows its machine name (ADR 0045)
    home: Optional[str] = None      # its $HOME: a session path under it is on this machine (dispatcher/sessionhost.py, item 373)


@dataclass(frozen=True)
class Worker:
    """How a worker is launched: the Orca agent id, the provider model id and the reasoning effort (worker-start --agent --model --effort)."""
    agent: str = 'pi'
    model: Optional[str] = 'anthropic/claude-sonnet-5-5'
    effort: Optional[str] = 'medium'
    machine: Optional[str] = None     # where the role must run (research: the Mac, the only machine with agy); None = placement decides


WORKER_KEYS = ('agent', 'model', 'effort', 'machine')


def parse_worker(block, base: Worker, where: str) -> Worker:
    block = block or {}
    unknown = set(block) - set(WORKER_KEYS)
    if unknown:
        raise ConfigError(f'dispatcher.yaml: {where} has unknown key "{sorted(unknown)[0]}" (use {", ".join(WORKER_KEYS)})')
    merged = Worker(**{k: block.get(k, getattr(base, k)) for k in WORKER_KEYS})
    if merged.effort and not merged.model:
        raise ConfigError(f'dispatcher.yaml: {where} sets effort without a model (worker-start needs --model for --effort)')
    return merged


@dataclass(frozen=True)
class Config:
    repos: Tuple[str, ...]
    steps: Tuple[Step, ...]
    worker: Worker
    machines: dict      # machine name (local, or an ssh host: brother-vm, my-pc, ...) -> Machine
    roles: dict = None                # role -> Worker, each one the default worker with that role's own keys on top
    warm_minutes: int = 60            # ADR 0014: resume a non-primary worker finished less than this long ago
    small_context_tokens: int = 50000  # ... or whose context is under this
    format: fmt.Limits = fmt.Limits()
    hold: Tuple[str, ...] = ()        # ADR 0046: repos whose tasks the tick leaves alone (no worker, page or issue)
    sync: Tuple[str, ...] = ()        # #578: paths the Mac copies to every other machine on each tick (dispatcher/sync.py)
    sweep_allow: Tuple[str, ...] = ()  # ADR 0035 item 11: regexes on a command line the sweep never ends (dispatcher/reap.py)

    @property
    def home_repo(self) -> str:
        """The factory's own repo: fix tasks, the wiki lint and adopted items go there, whatever order dispatcher.yaml lists repos in
        (acceptance test, 4 Dec 2026: a test repo listed first got the fix task and the wiki-lint worker)."""
        return next((r for r in self.repos if r.endswith('/software-factory')), self.repos[0] if self.repos else '')
    max_rework: int = 3               # returns to a step (failed verify, Send back) before the task stops for the owner (#559)
    max_spend_usd: float = 0          # #652: USD a task may spend since the owner's last reset before it stops for him (0 = no cap)

    @property
    def agent(self) -> str:
        return self.worker.agent

    def worker_for(self, role: str) -> Worker:
        return (self.roles or {}).get(role, self.worker)

    @property
    def runs(self) -> dict:
        return {m: v.run for m, v in self.machines.items()}

    def step(self, name: str) -> Optional[Step]:
        return next((s for s in self.steps if s.name == name), None)


def _did_you_mean(name, names):
    close = difflib.get_close_matches(str(name), names, n=1)
    return f' (did you mean "{close[0]}"?)' if close else ''


def parse(data: dict) -> Config:
    raw = data.get('steps') or []
    if not raw:
        raise ConfigError('dispatcher.yaml has no steps')
    steps, errors = [], []
    names = [s.get('name') for s in raw]
    for name in {n for n in names if names.count(n) > 1}:
        errors.append(f'duplicate step "{name}"')
    for s in raw:
        name = s.get('name')
        for key in set(s) - KEYS:
            errors.append(f'step "{name}": unknown key "{key}"')
        kind = s.get('kind')
        if kind not in KINDS:
            errors.append(f'step "{name}": kind must be one of {", ".join(KINDS)}')
        if kind == 'worker' and not s.get('role'):
            errors.append(f'step "{name}": a worker step needs a role')
        if kind == 'owner-gate':
            if s.get('gate') not in GATES:
                errors.append(f'step "{name}": an owner-gate needs a gate from {", ".join(GATES)}')
            if s.get('role'):
                errors.append(f'step "{name}": an owner-gate runs no worker, so it has no role')
        if s.get('when') not in (None, 'ui'):
            errors.append(f'step "{name}": when must be ui')
        for req in s.get('requires') or []:
            if req not in REQUIRES:
                errors.append(f'step "{name}": requires "{req}" is not one of {", ".join(REQUIRES)}')
        if not s.get('next'):
            errors.append(f'step "{name}": no next')
        for key in ('next', 'rework', 'on_fail', 'escalate_to'):
            target = s.get(key)
            if target and target != 'done' and target not in names:
                errors.append(f'step "{name}": {key} "{target}" is not a step{_did_you_mean(target, names)}')
        if s.get('max_rounds') is not None and not s.get('on_fail'):
            errors.append(f'step "{name}": max_rounds needs on_fail')
        if not errors:
            steps.append(Step(name=name, kind=kind, next=s['next'], role=s.get('role'), gate=s.get('gate'), when=s.get('when'),
                              requires=tuple(s.get('requires') or ()), rework=s.get('rework'), on_fail=s.get('on_fail'),
                              max_rounds=s.get('max_rounds'), escalate_to=s.get('escalate_to')))
    gates = [s.get('gate') for s in raw if s.get('kind') == 'owner-gate']
    for gate in {g for g in gates if gates.count(g) > 1}:
        errors.append(f'gate "{gate}" is on two steps')
    if errors:
        raise ConfigError('dispatcher.yaml: ' + '; '.join(errors))
    max_rework = data.get('max_rework', 3)
    if not isinstance(max_rework, int) or isinstance(max_rework, bool) or max_rework < 1:
        raise ConfigError('dispatcher.yaml: max_rework must be a whole number of 1 or more')
    max_spend = data.get('max_spend_usd', 0) or 0
    if not isinstance(max_spend, (int, float)) or isinstance(max_spend, bool) or max_spend < 0:
        raise ConfigError('dispatcher.yaml: max_spend_usd must be a number of dollars, 0 for no cap')
    machines = data.get('machines') or {'local': {}}
    for name in machines:
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', name):
            raise ConfigError(f'dispatcher.yaml: machine "{name}" must be local or an ssh host name (letters, digits, . _ -)')
    block = dict(data.get('worker') or {})
    per_role = block.pop('roles', None) or {}
    worker = parse_worker(block, Worker(), 'worker')
    roles = {role: parse_worker(own, worker, f'worker.roles.{role}') for role, own in per_role.items()}
    return Config(repos=tuple(data.get('repos') or ()), steps=tuple(steps), worker=worker, roles=roles,
                  machines={m: Machine(run=(v or {}).get('run'), max_workers=(v or {}).get('max_workers'), gate=(v or {}).get('gate'),
                                         wt_cap=tuple((v or {}).get('wt_cap') or ()), host=(v or {}).get('host'),
                                         home=(v or {}).get('home'))
                            for m, v in machines.items()},
                  warm_minutes=(data.get('resume') or {}).get('warm_minutes', 60),
                  small_context_tokens=(data.get('resume') or {}).get('small_context_tokens', 50000),
                  format=fmt.Limits.from_dict(data.get('format')), max_rework=max_rework, max_spend_usd=max_spend, sync=tuple(data.get('sync') or ()),
                  hold=tuple(data.get('hold') or ()),
                  sweep_allow=tuple(str(a) for a in (data.get('sweep') or {}).get('allow') or ()))


def load_config(path=None) -> Config:
    try:
        return parse(yaml.safe_load(Path(path or default_config_path()).read_text()) or {})
    except yaml.YAMLError as err:
        raise ConfigError(f'dispatcher.yaml is not valid YAML: {err}')


def applies(step: Step, ui: bool) -> bool:
    return step.when != 'ui' or ui


def resolve_next(config: Config, step: Step, ui: bool) -> str:
    """The step after `step`, skipping steps that need the ui label when the task has none."""
    name = step.next
    while name != 'done' and not applies(config.step(name), ui):
        name = config.step(name).next
    return name


def allowed_moves(config: Config, step: Step, ui: bool) -> set:
    return {resolve_next(config, step, ui)} | {t for t in (step.rework, step.on_fail, step.escalate_to) if t}


def gates_before(config: Config, step_name: str, ui: bool) -> list:
    """Owner gates a task must have passed to be at `step_name` (list order; 'done' needs every applicable gate)."""
    found = []
    for s in config.steps:
        if s.name == step_name:
            break
        if s.kind == 'owner-gate' and applies(s, ui):
            found.append(s)
    return found


# ---- actions -------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Move:
    to: str
    note: str


@dataclass(frozen=True)
class PostCard:
    gate: str


@dataclass(frozen=True)
class StartWorker:
    role: str
    step: str


@dataclass(frozen=True)
class ResumeWorker:
    ref: object       # the WorkerRef to message (the primary thread, or a non-primary worker of the step's role)
    step: str
    role: str


@dataclass(frozen=True)
class Merge:
    reason: str


@dataclass(frozen=True)
class StopTask:
    reasons: tuple    # what failed each time, oldest first


@dataclass(frozen=True)
class Wait:
    reason: str


def met(task, req: str) -> bool:
    if req == 'issue-spec':
        return bool(task.body.strip())
    return bool(task.artifacts.get(req))


def next_action(task, config: Config, now: float = 0.0):
    """What the dispatcher does for `task` now. A gate step without its approval gives PostCard, never Move or Merge."""
    step = config.step(task.step)
    if step is None:
        return Wait(f'unknown step "{task.step}"')
    if task.stopped:
        return Wait('stopped for the owner (needs:owner): Send back, Hold or Close on the card')
    if len(task.returns) >= config.max_rework and not (step.kind == 'owner-gate' and step.gate in task.approvals):
        return StopTask(task.returns)
    # #652, Warp's circuit breaker: runaway spend stops the task for the owner like runaway rework; his Send back starts the count again
    if config.max_spend_usd and getattr(task, 'spend_usd', 0) >= config.max_spend_usd and not (step.kind == 'owner-gate' and step.gate in task.approvals):
        return StopTask((f'spend: ${task.spend_usd:.2f} since the last reset, over the ${config.max_spend_usd:g} cap',))
    if not applies(step, task.ui):      # paino#144 sat at prototype after its ui marking was cleared (6 Dec 2026)
        return Move(resolve_next(config, step, task.ui), f'{step.name} is for UI work and this task has no screens')
    if task.docs_only and step.name in ('verify', 'merge-gate'):
        return Merge('docs-only PR (ADR 0018)')
    if step.role == 'prototype' and 'prototype' in task.approvals:
        return Move(resolve_next(config, step, task.ui), 'prototype approved in the design session (ADR 0021)')
    missing = [r for r in step.requires if not met(task, r)]
    if step.kind == 'owner-gate':
        if step.gate in task.approvals:
            if step.gate == 'merge':
                return Wait('merge needs pr') if not met(task, 'pr') else Merge('approved:merge')
            return Move(resolve_next(config, step, task.ui), f'{step.gate} approved')
        if selfrun.factory(task.repo):        # owner, 8 Dec 2026: software-factory work never opens an owner page
            if step.gate == 'grill' and task.design is None:
                return StartWorker('grill', step.name)
            if step.gate == 'grill' and met(task, 'grill-page') and SELF_GRILL not in task.design.sent:
                return ResumeWorker(task.design, SELF_GRILL, 'grill')     # a session that opened a page answers it itself
            return Wait(selfrun.gate_wait(task, step.gate))
        if missing:
            return Wait(f'{step.name} needs {", ".join(missing)}')
        if step.gate == 'grill' and task.design is None:
            return StartWorker('grill', step.name)      # the primary thread runs the grill (ADR 0019)
        if step.gate == 'grill' and not met(task, 'grill-page'):
            return Wait('the grill thread has not said its page is up (dispatch grill-ready)')
        return PostCard(step.gate)
    if missing:
        return Wait(f'{step.name} needs {", ".join(missing)}')
    if any(w.dispatch == 'pending' for w in task.workers):
        return Wait('a worker-start was not confirmed; check Orca and fix the workers block by hand')
    if step.role == 'review':
        return _verify(task, config, step)
    # ADR 0024: the design session serves the design steps; the build starts the ticket's one implementor, fresh, briefed from the issue
    ref = task.design if step.role in DESIGN_ROLES else task.implementor
    if ref is None:
        return StartWorker(step.role if step.role in DESIGN_ROLES else 'build', step.name)
    if ref.done or step.role in ref.finished:
        return Move(resolve_next(config, step, task.ui), f'{step.role} done')
    if step.name in ref.sent:
        return Wait(f'{ref.role} worker already told about {step.name}')
    return ResumeWorker(ref, step.name, step.role)


REVIEW_NOTE = 'the reviewer requested changes'     # verify -> build for a review round; max_rounds counts these, never max_rework


def verdict(task) -> Optional[str]:
    """The review verdict for the PR's head: 'approve', 'changes' or None. A head with none takes the verdict recorded for the same patch
    (a rebase or a merge of main leaves the patch alone, ADR 0005)."""
    at = [v for c, v in task.reviews if task.head and c == task.head]
    if at:
        return at[-1]
    patch, _, said = (task.artifacts.get('review-verdict') or '').partition(' ')
    return said if said and task.patch and patch == task.patch else None


def rounds(task) -> int:
    """Review rounds so far: the PR heads the reviewer requested changes at."""
    return len({c for c, v in task.reviews if v == 'changes'})


def reviewed(task, config: Optional[Config] = None) -> bool:
    """The merge gate may open: the reviewer approved this head, or it asked for changes max_rounds times (the page shows what is open)."""
    step = config.step('verify') if config else None
    said = verdict(task)
    return said == 'approve' or (said == 'changes' and rounds(task) >= ((step and step.max_rounds) or 3))


def _verify(task, config: Config, step: Step):
    """ADR 0046 (owner, 9 Dec 2026): Sonnet builds, a fresh Opus reviewer worker reviews every PR in a normal GitHub PR review, at most
    max_rounds rounds. The reviewer is a worker of its own, never the implementor's child; the same one reviews each new head. Request
    changes goes back to build; approve, or request changes at the last round, opens the merge gate with the review page the reviewer
    built. A conflict fix of a reviewed PR is no change (owner, 7 Dec 2026, sf#736) and gets no new review."""
    if task.artifacts.get('conflict-fix'):     # owner, 7 Dec 2026: a merge-conflict fix is no change; it was reviewed before the Merge
        return Move(resolve_next(config, step, task.ui), 'conflict fix: nothing changed, no new review')
    if not task.head:
        return Wait('verify waits to read the PR head')
    said, done = verdict(task), rounds(task)
    if said == 'approve':
        return Move(resolve_next(config, step, task.ui), f'the reviewer approved head {task.head[:8]}')
    if said == 'changes' and done >= (step.max_rounds or 3):
        return Move(step.escalate_to or resolve_next(config, step, task.ui),
                    f'{done} review rounds; the merge gate opens with the open findings on the review page')
    if said == 'changes':
        return Move(step.on_fail, f'{REVIEW_NOTE} at head {task.head[:8]} (round {done} of {step.max_rounds or 3})')
    reviewer = task.reviewer
    if reviewer is None:
        return StartWorker('review', step.name)
    told = f'review:{task.head[:12]}'
    if reviewer.patch_id == task.head or told in reviewer.sent:
        return Wait(f'verify waits on the reviewer\'s GitHub review of head {task.head[:8]}')
    return ResumeWorker(reviewer, told, 'review')
