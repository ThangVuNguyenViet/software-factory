"""Worker model routing (sf#424, docs/agents/model-routing.md): which model a worker runs on, the ledger of every launch, and the
escalation rule. Core logic only; libexec/worker-start is the CLI and runs `runpane agents start`.

Ledger: one JSON line per event in $SF_WORKER_MODELS_LEDGER (default ~/.dsh/state/worker-models.jsonl).
  launch  {event, ts, session, todo, pane, panel, task_class, model, reason, attempt, escalated_from}
  failed  {event, ts, todo, model}              a worker that failed on its model
  done    {event, ts, todo, model, pr, resume}  a worker that finished; pr and Pi resumeId feed libexec/model-report
  orchestrator {event, ts, session, resume}     an orchestrator's Pi session, for the coordination ratio
"""

import json
import os
import time
from pathlib import Path

PROVIDER = 'claude-code'
MODELS = {
    'haiku': 'claude-haiku-4-5-20251001',
    'sonnet': 'claude-sonnet-5-5',
    'opus': 'claude-opus-5-5',
    'fable': 'claude-fable-5-5',
}
LADDER = ['haiku', 'sonnet', 'opus']
CLASSES = {
    'mechanical': 'haiku',
    'coding': 'sonnet',
    'planning': 'opus',
    'architecture': 'opus',
    'risky-review': 'opus',
    'hard-debug': 'opus',
}
DEFAULT_CLASS = 'coding'
FAILURES_BEFORE_ESCALATION = 2


class Refused(Exception):
    pass


def ledger_path():
    return Path(os.environ.get('SF_WORKER_MODELS_LEDGER') or Path.home() / '.dsh' / 'state' / 'worker-models.jsonl')


def rows(path=None):
    path = Path(path) if path else ledger_path()
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append(row, path=None):
    path = Path(path) if path else ledger_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a') as handle:
        handle.write(json.dumps(row, sort_keys=True) + '\n')


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def tier(model):
    """'haiku' / 'sonnet' / 'opus' for a short name or a full model id."""
    for name in (*LADDER, 'fable'):
        if name in str(model).lower():
            return name
    raise Refused(f'unknown model {model!r}: use one of {", ".join(LADDER)}')


def choose(task_class=None, model=None, reason=None, person_said=None):
    """(tier, reason) for a launch. An explicit model needs its reason; fable needs the person's own words."""
    if not (reason or '').strip():
        raise Refused('a launch needs a one-line --reason for its model')
    if model:
        chosen = tier(model)
    else:
        task_class = task_class or DEFAULT_CLASS
        if task_class not in CLASSES:
            raise Refused(f'unknown task class {task_class!r}: use one of {", ".join(CLASSES)}')
        chosen = CLASSES[task_class]
    if chosen == 'fable' and not (person_said or '').strip():
        raise Refused('fable only when the person asks in their own words: pass --person-said "<their quote>"')
    return chosen, reason.strip()


def history(todo, path=None):
    return [r for r in rows(path) if r.get('todo') == todo]


def decide(todo, path=None):
    """What to do for a todo that has launched before: {'action': 'fresh'|'retry'|'escalate'|'blocked', 'model', 'attempt',
    'escalated_from'}. Two failures on a model move to the next one up, once; failing twice there (or on opus) stops."""
    past = history(todo, path)
    launches = [r for r in past if r.get('event') == 'launch']
    if not launches:
        return {'action': 'fresh', 'attempt': 1}
    last = launches[-1]
    model = tier(last['model'])
    failed = sum(1 for r in past[past.index(last) :] if r.get('event') == 'failed' and tier(r['model']) == model)
    done = any(r.get('event') == 'done' for r in past[past.index(last) :])
    attempt = len(launches) + 1
    if done:
        return {'action': 'blocked', 'model': model, 'attempt': attempt, 'why': 'the todo already finished'}
    if failed < FAILURES_BEFORE_ESCALATION:
        return {'action': 'retry', 'model': model, 'attempt': attempt}
    escalated = any(r.get('escalated_from') for r in launches)
    if escalated or model == LADDER[-1]:
        return {
            'action': 'blocked',
            'model': model,
            'attempt': attempt,
            'why': f'{todo} failed twice on {model}' + (' after escalating' if escalated else '') + ': report blocked to the orchestrator',
        }
    return {'action': 'escalate', 'model': LADDER[LADDER.index(model) + 1], 'escalated_from': model, 'attempt': attempt}


def command(chosen, name, prompt, repo=None, todo=None, pane=None):
    """The `runpane agents start` argv after the runpane binary."""
    argv = ['agents', 'start', '--agent', 'pi', '--tool-command', f'pi --model {PROVIDER}/{MODELS[chosen]}']
    if repo:
        argv += ['--repo', repo]
    if pane:
        argv += ['--pane', pane]
    argv += ['--name', name]
    if todo:
        argv += ['--todo', todo]
    argv += ['--prompt', prompt, '--yes', '--json']
    return argv


def launch_row(chosen, reason, task_class, session=None, todo=None, pane=None, panel=None, attempt=1, escalated_from=None):
    return {
        'event': 'launch',
        'ts': now(),
        'session': session,
        'todo': todo,
        'pane': pane,
        'panel': panel,
        'task_class': task_class,
        'model': chosen,
        'reason': reason,
        'attempt': attempt,
        'escalated_from': escalated_from,
    }
