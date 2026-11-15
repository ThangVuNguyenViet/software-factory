#!/usr/bin/env python3
"""Hands the tasks of plans/reports/loop/dispatch.json to the harness, once per loop event, with no timer and no retry loop.

  python3 loop/scripts/launch.py            # hand over what the loop may start by itself (only when loop.yaml autostart.launch is true)
  python3 loop/scripts/launch.py --dry-run  # say which tasks it would hand over, and the command of each
  python3 loop/scripts/launch.py --owner    # the owner's `start <n>` (run_loop.py --start): hand its tasks over now

Every task's prompt is written to plans/reports/loop/starts/<task>.md. How a task starts belongs to the harness, never to the loop: loop.yaml's
`autostart.start_command` is run once per task with that file as its last argument and the task in LOOP_TASK, LOOP_TASK_NAME, LOOP_REPO,
LOOP_ISSUE (an issue only), LOOP_PROJECT and LOOP_PROMPT_FILE. With no command set, nothing starts: the prompts wait in starts/ for the
harness that runs the workers, and the owner's list proposes them.
Nothing starts twice: a task the loop's own record (started.json, loop.running_work) shows running is skipped, and a start is recorded only
when its command succeeds. The loop starts by itself only while loop.yaml says `autostart.launch: true`, within `autostart.max_running`.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

from loop import ROOT, SKILL, SOURCES, STARTED, every_ticket, label, load_spec, load_started, max_running, project_of, running_work

LOOP = ROOT / 'plans/reports/loop'
NAME_LIMIT = 100  # a short display name for the harness's list of sessions


UI_WORDS = re.compile(r'\b(ui|ux|screens?|pages?|landing|layout|design|mockups?|dashboard|frontend|css|styling|redesign)\b', re.IGNORECASE)


def is_ui(ticket):
    """A ticket that builds something a person sees: its title or body names a screen, page or design."""
    return bool(UI_WORDS.search(f'{ticket.get("title", "")}\n{ticket.get("body", "")}'))


def ui_research_first(ticket):
    """The first lines of a UI ticket's prompt: the worker gate refuses its UI files until the research is done, so start there."""
    if not is_ui(ticket):
        return ''
    return (
        f'This ticket builds UI. Start with the ui-research procedure, before any UI file: '
        f'`{ROOT}/bin/skill-run {ROOT}/procedures/ui-research --input start.json` with topic, screen and minimum. '
        'The worker gate refuses UI files until its references.json holds the studied references, and bin/ui-references fails the PR '
        'unless its description cites them.\n\n'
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
            'explainer page, then file the tickets `ready-for-agent` without waiting; the owner starts them with `start <n>`.\n'
            + routine
        )
    return ui_research_first(task['ticket']) + text.replace('{queue}', json.dumps([task['ticket']], indent=2)) + unattended + routine


def session_name(task):
    """The display name a harness may give the task: `propose <lane>` for a lane, the ticket's label and title for a ticket."""
    if task['step'] == 'eligibility':
        return 'ticket loop eligibility answers'
    if task['step'] == 'propose':
        return f'propose {task["lane"]}'
    return f'{label(task["ticket"])}: {task["ticket"]["title"]}'[:NAME_LIMIT]


def task_env(task, sources, prompt_file):
    """What the start command is told about its one task, in the environment."""
    env = {'LOOP_TASK': key(task), 'LOOP_TASK_NAME': session_name(task), 'LOOP_PROMPT_FILE': str(prompt_file)}
    if task['step'] == 'start':
        ticket = task['ticket']
        env |= {'LOOP_REPO': ticket['repo'], 'LOOP_PROJECT': project_of(ticket['repo'], sources)}
        if ticket.get('source') == 'github':
            env['LOOP_ISSUE'] = str(ticket['number'])
    else:
        env['LOOP_PROJECT'] = task.get('project') or 'software-factory'
    return env


def start_command(autostart):
    """loop.yaml's `autostart.start_command` as a list of words, or None when the harness starts tasks itself."""
    command = (autostart or {}).get('start_command')
    if isinstance(command, str):
        command = command.split()
    return list(command) if command else None


def todo(dispatch, running, autostart, owner):
    """The tasks to start now: none already running; for the loop's own start, only what the room leaves (eligibility takes none)."""
    waiting = [task for task in dispatch.get('tasks', []) if key(task) not in running]
    if owner:
        return waiting
    room = max(0, max_running(autostart) - len([r for r in running if r != 'eligibility']))
    picked = []
    for task in waiting:
        if task['step'] == 'eligibility' or room > 0:
            picked.append(task)
            room -= task['step'] != 'eligibility'
    return picked


def prompt_path(task):
    return LOOP / 'starts' / (re.sub(r'[^\w.-]+', '-', key(task)).strip('-') + '.md')


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def launch(dry_run=False, owner=False, run=None, sources=None, every=None, started=None):
    """Hands each task that may start now to the harness. The owner's `start <n>` (owner=True) hands its tickets over at once; the loop
    does so by itself only when loop.yaml `autostart.launch` is true. Every hand-over is logged to events.jsonl."""
    dispatch = json.loads((LOOP / 'dispatch.json').read_text()) if (LOOP / 'dispatch.json').exists() else {}
    autostart = load_spec().get('autostart', {})
    if not owner and not autostart.get('launch'):
        return {'launched': [], 'would_launch': [key(t) for t in dispatch.get('tasks', [])], 'off': True}
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    started = load_started() if started is None else started
    running = running_work(started, every_ticket() if every is None else every)
    tasks = todo(dispatch, running, autostart, owner)
    skipped = [key(t) for t in dispatch.get('tasks', []) if key(t) in running]
    command = start_command(autostart)
    if dry_run:
        return {'launched': [], 'would_launch': [key(t) for t in tasks], 'already_running': skipped,
                'commands': [command + [str(prompt_path(t))] for t in tasks] if command else None}
    run = run or (lambda words, env: subprocess.run(words, text=True, capture_output=True, cwd=ROOT, env={**os.environ, **env}))
    (LOOP / 'starts').mkdir(parents=True, exist_ok=True)
    launched, waiting, failed = [], [], {}
    for task in tasks:
        path = prompt_path(task)
        path.write_text(prompt(task))
        if not command:
            waiting.append(key(task))
            log({'handed_off': key(task), 'prompt': str(path), 'by': 'owner' if owner else 'loop', 'at': now()})
            continue
        done = run(command + [str(path)], task_env(task, sources, path))
        if done.returncode:
            failed[key(task)] = (done.stderr or done.stdout).strip()[-300:]
            continue
        launched.append(key(task))
        if task['step'] != 'eligibility':
            started[key(task)] = {'at': now()}
        log({'launched': key(task), 'by': 'owner' if owner else 'loop', 'output': done.stdout.strip()[-200:], 'at': now()})
    if launched:
        # Only what still runs is kept: a start that closed, went to review or aged out has freed its room for good.
        kept = {name: record for name, record in started.items() if name in running or name in launched}
        STARTED.write_text(json.dumps(kept, indent=2) + '\n')
    outcome = {'launched': launched, 'already_running': skipped}
    if waiting:
        outcome |= {'waiting_for_harness': waiting, 'prompts': str(LOOP / 'starts')}
    return outcome | ({'failed': failed} if failed else {})


def log(event):
    with open(LOOP / 'events.jsonl', 'a') as events:
        events.write(json.dumps(event) + '\n')


if __name__ == '__main__':
    from run_loop import with_yaml

    with_yaml(__file__)
    parser = argparse.ArgumentParser()
    parser.add_argument('--dry-run', action='store_true')
    parser.add_argument('--owner', action='store_true', help="the owner's start <n>: hand the dispatched tasks over now")
    args = parser.parse_args()
    outcome = launch(args.dry_run, args.owner)
    print(json.dumps(outcome, indent=2))
    sys.exit(1 if outcome.get('failed') else 0)
