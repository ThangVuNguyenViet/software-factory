#!/usr/bin/env python3
"""Starts the tasks of plans/reports/loop/dispatch.json through Pane (harness.py: `runpane profiles launch`), once per
loop event, with no timer and no retry loop.

  python3 loop/scripts/launch.py            # start what the loop may start by itself (only when loop.yaml autostart.launch is true)
  python3 loop/scripts/launch.py --dry-run  # say which tasks it would start and what the harness would be asked for each
  python3 loop/scripts/launch.py --owner    # the owner's `start <n>` (run_loop.py --start): start its tasks now

Nothing starts twice: the harness says what runs first, and a task whose ticket or lane already runs is skipped. A harness that cannot
be read or cannot start anything starts nothing: the run degrades to propose-only, says so in one line (`note`, also on stderr) and
exits 0, so the merge event and the proposal go on.
Pane's load gate holds a start while the Mac is busy and answers `machine_busy`: the harness reports that start as waiting (not started,
not failed) and the next event tries it again.
A ticket starts only when `bin/sdlc check --gate start` lets it (loop.start_refusal): the owner's `start <n>` and the loop's own start
alike. One it refuses is listed under `refused` with what it lacks and logged to events.jsonl; a check that cannot answer refuses too.
Nothing starts without the owner's `start <n>` while loop.yaml says `autostart.launch: false`; when it is true, the loop starts tickets by
itself within `autostart.max_running`, counting the loop's running work.
No run starts without a recorded approval (owner, 2026-11-26, pane/proposals.py): the owner's `start <n>` is that approval and is
recorded as one for each ticket it names; a task the loop picks by itself carries none, so the harness refuses it (`not approved`)
and it stays proposed until the owner starts it.
"""

import argparse
import json
import re
import sys
import time

import harness as harnesses
from loop import ROOT, SKILL, SOURCES, label, load_spec, max_running, start_refusal

LOOP = ROOT / 'plans/reports/loop'
NAME_LIMIT = 100  # a session's display name holds at most 100 characters


UI_WORDS = re.compile(r'\b(ui|ux|screens?|pages?|landing|layout|design|mockups?|dashboard|frontend|css|styling|redesign)\b', re.IGNORECASE)


def is_ui(ticket):
    """A ticket that builds something a person sees: its title or body names a screen, page or design."""
    return bool(UI_WORDS.search(f'{ticket.get("title", "")}\n{ticket.get("body", "")}'))


def ui_research_first(ticket):
    """The first lines of a UI ticket's prompt: the UI gates refuse its change until the research is done, so start there."""
    if not is_ui(ticket):
        return ''
    return (
        f'This ticket builds UI. Start with the ui-research skill (`{ROOT}/procedures/ui-research/SKILL.md`; follow its steps yourself, '
        'with topic, screen and minimum), before any UI file. bin/ship ui-references fails the PR unless it commits the references.json with the studied references and its '
        'description cites them, and bin/ship ui-audit fails the UI it touches on design findings.\n\n'
    )


def key(task):
    if task['step'] == 'eligibility':
        return 'eligibility'
    return f'propose:{task["lane"]}' if task['step'] == 'propose' else f'{task["ticket"]["repo"]}#{task["ticket"]["number"]}'


def prompt(task):
    """The template the task names, filled in for this one task. A worker runs unattended, so nothing in it waits for an answer."""
    text = (SKILL / task['template']).read_text().replace('{checkout}', str(ROOT))
    routine = '\n\n' + (SKILL / 'assets/routine.md').read_text()
    unattended = (
        '\n\nYou run unattended, started by the ticket loop: nobody answers questions while you work. Where a step says to wait for the owner, '
        'take the recommended answer, write it down where the owner will see it (the review page or the PR), and go on. Stop at the review page.\n'
    )
    if task['step'] == 'eligibility':
        return text.replace('{pending}', json.dumps(task['pending'], indent=2)) + unattended
    if task['step'] == 'propose':
        return (
            f'Lane: {task["lane"]}. Nothing in this lane is ready to start or running.\n\n'
            + text
            + unattended
            + "At the procedure's grill step, answer the questions yourself with your recommended answers and put them on the idea "
            'explainer page, then file the tickets `ready-for-agent` without waiting; the owner starts them with `start <n>`.\n' + routine
        )
    return ui_research_first(task['ticket']) + text.replace('{queue}', json.dumps([task['ticket']], indent=2)) + unattended + routine


def session_name(task):
    """The session's display name. A lane's is `propose <lane>` and a legacy file's starts with its label: the harness reads both back."""
    if task['step'] == 'eligibility':
        return 'ticket loop eligibility answers'
    if task['step'] == 'propose':
        return f'propose {task["lane"]}'
    return f'{label(task["ticket"])}: {task["ticket"]["title"]}'[:NAME_LIMIT]


def todo(dispatch, running, autostart, owner):
    """The tasks to start now: none a live session already runs; for the loop's own start, only what the room leaves (eligibility and a
    merge conflict's short agent take none)."""
    waiting = [task for task in dispatch.get('tasks', []) if key(task) not in running]
    if owner:
        return waiting
    room = max(0, max_running(autostart) - len([r for r in running if r != 'eligibility' and not str(r).startswith('agent:')]))
    picked = []
    for task in waiting:
        if task['step'] == 'eligibility' or room > 0:
            picked.append(task)
            room -= task['step'] != 'eligibility'
    return picked


def propose_only(name, why, waiting, note=None):
    """The outcome when the harness cannot be reached: nothing started, one line saying so."""
    note = note or f'loop: the {name} harness could not be reached ({why}); proposing only, nothing started'
    print(note, file=sys.stderr)
    return {'launched': [], 'would_launch': waiting, 'harness': name, 'propose_only': True, 'note': note}


def log(entry):
    LOOP.mkdir(parents=True, exist_ok=True)
    with open(LOOP / 'events.jsonl', 'a') as events:
        events.write(json.dumps({**entry, 'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}) + '\n')


def gated(tasks, gate, owner):
    """(the tasks that may start, {key: what each refused ticket lacks}). Only a ticket's start is gated; a lane's proposal is not."""
    allowed, refused = [], {}
    for task in tasks:
        missing = gate(task['ticket']) if task['step'] == 'start' else []
        if missing:
            refused[key(task)] = missing
        else:
            allowed.append(task)
    return allowed, refused


def owner_approval(task):
    """The owner's `start <n>` names this task: recorded as its approval, so the harness's guard lets it start."""
    sys.path.insert(0, str(ROOT / 'pane'))
    import proposals

    name = key(task)
    found = proposals.from_answer(name, name, f'start {name}', 'your start <n> (run_loop.py --start)', time.strftime('%Y-%m-%dT%H:%M:%S%z'),
                                  'you', 'start <n>')  # fmt: skip
    return found['id']


def launch(dry_run=False, owner=False, harness=None, sources=None, spec=None, gate=start_refusal):
    """Starts each task that may start now through the harness. The owner's `start <n>` (owner=True) starts its tickets at once; the loop
    starts tasks by itself only when loop.yaml `autostart.launch` is true. A ticket `gate` refuses (bin/sdlc check --gate start) does
    not start. Every start and refusal is logged to events.jsonl."""
    dispatch = json.loads((LOOP / 'dispatch.json').read_text()) if (LOOP / 'dispatch.json').exists() else {}
    spec = spec or load_spec()
    autostart = spec.get('autostart', {})
    every = [key(t) for t in dispatch.get('tasks', [])]
    harness = harness or harnesses.chosen(spec)
    if getattr(harness, 'unreachable', None):
        return propose_only(harness.name, harness.unreachable, every, note=f'loop: {harness.unreachable}; proposing only, nothing started')
    if not owner and not autostart.get('launch'):
        return {'launched': [], 'would_launch': every, 'off': True, 'harness': harness.name}
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    try:
        running = harness.taken(sources, strict=True)
    except harnesses.Unreachable as failed:
        return propose_only(harness.name, failed, every)
    tasks, refused = gated(todo(dispatch, running, autostart, owner), gate, owner)
    skipped = [key(t) for t in dispatch.get('tasks', []) if key(t) in running]
    gate_said = {'refused': refused} if refused else {}
    if dry_run:
        return {
            'launched': [],
            'would_launch': [key(t) for t in tasks],
            'already_running': skipped,
            'harness': harness.name,
            'commands': [harness.preview(t, session_name(t), sources) for t in tasks],
            **gate_said,
        }
    for name, missing in refused.items():
        log({'refused': name, 'by': 'owner' if owner else 'loop', 'missing': missing})
    LOOP.mkdir(parents=True, exist_ok=True)
    started, failed = [], {}
    for task in tasks:
        if owner and not task.get('approval'):
            task['approval'] = owner_approval(task)
        try:
            ok, detail = harness.start(task, session_name(task), prompt(task), sources, owner)
        except harnesses.Unreachable as why:
            outcome = propose_only(harness.name, why, [key(t) for t in tasks if key(t) not in started])
            return {**outcome, 'launched': started, **gate_said}
        if not ok:
            failed[key(task)] = detail
            continue
        started.append(key(task))
        log({'launched': key(task), 'by': 'owner' if owner else 'loop', 'harness': harness.name, 'session': detail})
    return {
        'launched': started,
        'already_running': skipped,
        'harness': harness.name,
        **({'failed': failed} if failed else {}),
        **gate_said,
    }


if __name__ == '__main__':
    from run_loop import with_yaml

    with_yaml(__file__)
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--owner', action='store_true', help="the owner's start <n>: start the dispatched tasks now")
    args = parser.parse_args()
    outcome = launch(args.dry_run, args.owner)
    print(json.dumps(outcome, indent=2))
    sys.exit(1 if outcome.get('failed') else 0)
