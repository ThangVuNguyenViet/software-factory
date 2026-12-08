"""`dispatch status`: every task, its step, machine and what it waits on. One block per task, each passing fmt.check; ids go on Refs."""
from __future__ import annotations

from . import fmt, ledger, steps


def waiting_on(task, config) -> str:
    if len(task.step_labels) > 1:
        return f'you: {len(task.step_labels)} step labels on one issue ({", ".join(task.step_labels)})'
    act = steps.next_action(task, config)
    step = config.step(task.step)
    if isinstance(act, steps.PostCard):
        return f'your answer at the {act.gate} gate' if act.gate != 'grill' else 'your answer on the grill page'
    if isinstance(act, steps.StopTask):
        return f'the next tick, which stops it after {len(act.reasons)} returns'
    if isinstance(act, steps.StartWorker):
        return f'a {act.role} worker to start'
    if isinstance(act, steps.Move):
        return f'the next tick, which moves it to {act.to}'
    if isinstance(act, steps.ResumeWorker):
        return f'the next tick, which tells the {act.ref.role} worker about {act.step}'
    if act.reason.endswith('worker already started') or 'already told about' in act.reason:
        return f'the {step.role} worker to finish'
    return 'your answer on the stopped-task card' if task.stopped else act.reason


def machine(task) -> str:
    return task.workers[-1].machine if task.workers else 'none yet'


def block(task, config) -> str:
    if task.signal and task.stalled is not None:
        # sf#898: the night watch's release-stalled label; its latest comment is the why (ids scrubbed, they go on Refs)
        why = f'\nStuck until its fix is on production. {fmt.scrub(task.stalled)}'     # its own paragraph (fmt.check)
    else:
        why = f'Waiting on: {waiting_on(task, config)}.'
    text = (f'{task.title}\nStep: {task.step}. Machine: {machine(task)}.\n{why}')
    missing = ledger.gates_without_state(task)
    if missing:
        text += f'\nState comment missing at the {", ".join(missing)} gate.'
    refs = [task.id] + [w.dispatch for w in task.workers]
    return text + '\nRefs: ' + ', '.join(refs)


def render(tasks, config) -> str:
    if not tasks:
        return 'No open tasks.'
    out = []
    for task in sorted(tasks, key=lambda t: t.id):
        text = block(task, config)
        problems = fmt.check(text)
        if problems:
            text = f'{task.title}\nStep: {task.step}.\nRefs: {task.id}'
        out.append(text)
    return '\n\n'.join(out)
