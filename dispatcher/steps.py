"""The step machine: the graph from dispatcher.yaml, load-time validation, and next_action (a pure function of a Task)."""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple

import yaml

from . import fmt

DESIGN_ROLES = ('grill', 'prototype')     # the design session's roles (ADR 0024)

GATES = ('grill', 'prototype', 'merge')          # the three owner gates (ADR 0001)
# sf#868 (owner, 8 Dec 2026: "for any software factory work: auto merge & auto approve grill based on recommendations"): for a repo
# listed under `auto_gates`, these two gates get no owner page; the design session approves on its recommendations, the PR merges itself
AUTO_GATES = ('grill', 'merge')
AUTO_GRILL = 'grill-auto'       # the one message telling a design session whose page is up to finish the grill on its recommendations
AUTO_MERGE_WAIT = 'factory work merges on its own'     # a wait on the PR's checks, outside the task: never a quiet wait (bin/dispatch)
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
    gate: Optional[str] = None      # spawn gate script; default $GOD_SPAWN_GATE or GOD's home
    wt_cap: Tuple[str, ...] = ()    # repo checkouts on this machine that `wt-cap` cleans each tick (merged, pushed, clean worktrees only)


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
    retro_sample: int = 0             # #561: one merged task in this many gets a retro (0 = none); friction always does
    judge_sample: int = 0             # #660: one merged task in this many gets the judge (0 = none)
    sync: Tuple[str, ...] = ()        # #578: paths the Mac copies to every other machine on each tick (dispatcher/sync.py)
    auto_gates: Tuple[str, ...] = ()  # sf#868: repos whose grill and merge gates get no owner page (AUTO_GATES)

    def answers_gates(self, repo: str) -> bool:
        """sf#868: the repo's grill is approved by its design session on its recommendations and its PR merges itself."""
        return repo in self.auto_gates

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
                                         wt_cap=tuple((v or {}).get('wt_cap') or ()))
                            for m, v in machines.items()},
                  warm_minutes=(data.get('resume') or {}).get('warm_minutes', 60),
                  small_context_tokens=(data.get('resume') or {}).get('small_context_tokens', 50000),
                  format=fmt.Limits.from_dict(data.get('format')), max_rework=max_rework, max_spend_usd=max_spend, sync=tuple(data.get('sync') or ()),
                  auto_gates=tuple(data.get('auto_gates') or ()),
                  retro_sample=int((data.get('retro') or {}).get('sample', 0)),
                  judge_sample=int((data.get('judge') or {}).get('sample', 0)))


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
        if step.gate in AUTO_GATES and config.answers_gates(task.repo):
            return _auto_gate(task, step)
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
    if step.role == 'verifier':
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


def _auto_gate(task, step: Step):
    """sf#868: a gate the owner said to answer without him. Never a PostCard, so no page opens for him and none is on his waiting list.
    The grill: the design session answers each question on its recommendation and runs `dispatch approve --by auto`; a session whose page
    is already up (started before this, and waiting on the owner) is told once to finish that way. The merge: bin/dispatch records the
    approval once the PR merges cleanly (the pre-merge check) and its checks are green; until then it waits here."""
    if step.gate == 'grill':
        if task.design is None:
            return StartWorker('grill', step.name)
        if met(task, 'grill-page') and AUTO_GRILL not in task.design.sent:
            return ResumeWorker(task.design, AUTO_GRILL, 'grill')
        return Wait('factory work (owner, 8 Dec 2026): the design session answers on its recommendations and approves the spec itself')
    return Wait(f'{AUTO_MERGE_WAIT} once its checks are green (owner, 8 Dec 2026); they are not green yet')


def _verify(task, config: Config, step: Step):
    """One primary thread per task (ADR 0019, owner 5 Dec 2026: "a bunch of sessions" per task): verify never starts a session of its own.
    The implementor's critic-decide decides whether verify runs; for a big PR the primary thread runs the independent critic as its child
    (a fresh subagent or child worker on the frozen head), fixes the Must-Fix and reports `worker-done --role verifier`, which records the
    patch it verified. A changed patch is verified again (ADR 0005), except a conflict fix of a verified PR: one critic per PR (owner,
    7 Dec 2026, sf#736: "the cap IS PER PR"), so the warm worker's merge of main gets no new critic and the PR merges on the standing Merge."""
    primary = task.implementor
    if task.artifacts.get('conflict-fix'):     # owner, 7 Dec 2026: a merge-conflict fix is no change; it was verified before the Merge
        return Move(resolve_next(config, step, task.ui), 'conflict fix: nothing changed, no critic')
    if task.critic is None:
        if primary and 'critic-decide' not in primary.sent:   # acceptance, 4 Dec 2026: PRs sat at verify; tell the implementor once
            return ResumeWorker(primary, 'critic-decide', 'build')
        return Wait('verify waits for critic-decide on the PR')
    if task.critic == 'small':
        return Move(resolve_next(config, step, task.ui), 'critic-decide: small, no verify')
    if task.patch and task.artifacts.get('verified-patch') == task.patch:
        return Move(resolve_next(config, step, task.ui), 'verified this patch')
    if primary is None:
        return StartWorker('build', step.name)     # no implementor: one starts, briefed from the ledger (ADR 0023, 0024)
    told = f'verify:{(task.patch or "")[:12]}'
    if told in primary.sent:
        return Wait('the primary thread is running the critic on this patch')
    return ResumeWorker(primary, told, 'build')
