#!/usr/bin/env python3
"""Starts the tasks of plans/reports/loop/dispatch.json as AO worker sessions, once per loop event, with no timer and no retry loop.

  python3 loop/scripts/launch.py            # start what the loop may start by itself (only when loop.yaml autostart.launch is true)
  python3 loop/scripts/launch.py --dry-run  # say which tasks it would start and the `ao spawn` of each
  python3 loop/scripts/launch.py --owner    # the owner's `start <n>` (run_loop.py --start): start its tasks now

A task is one `ao spawn --project <p> --issue <n> --name ... --prompt ...`: AO makes the worktree, runs the worker, reviews and merges.
Nothing starts twice: AO's live sessions are read first (`ao session ls --json`), and a task whose ticket or lane already has a live
session is skipped. An AO that cannot be read starts nothing.
Every start goes through the Mac's start queue (`bin/capacity wait`): it waits for room instead of being refused.
Nothing starts without the owner's `start <n>` while loop.yaml says `autostart.launch: false`; when it is true, the loop starts tickets by
itself within `autostart.max_running`, counting the loop's live sessions.
"""

import argparse
import json
import os
import re
import subprocess
import sys
import time

from loop import ROOT, SKILL, SOURCES, ao_command, ao_sessions, label, load_spec, max_running, project_of, running_sessions

LOOP = ROOT / 'plans/reports/loop'
NAME_LIMIT = 100  # AO's display names hold at most 100 characters


UI_WORDS = re.compile(r'\b(ui|ux|screens?|pages?|landing|layout|design|mockups?|dashboard|frontend|css|styling|redesign)\b', re.IGNORECASE)


def is_ui(ticket):
    """A ticket that builds something a person sees: its title or body names a screen, page or design."""
    return bool(UI_WORDS.search(f'{ticket.get("title", "")}\n{ticket.get("body", "")}'))


def ui_research_first(ticket):
    """The first lines of a UI ticket's prompt: the UI gates refuse its change until the research is done, so start there."""
    if not is_ui(ticket):
        return ''
    return (
        f'This ticket builds UI. Start with the ui-research procedure, before any UI file: '
        f'`{ROOT}/bin/skill-run {ROOT}/procedures/ui-research --workdir <the project checkout> --input start.json` with topic, screen '
        'and minimum. bin/ship ui-references fails the PR unless it commits the references.json with the studied references and its '
        'description cites them, and bin/ui-audit fails the UI it touches on design findings.\n\n'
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
    """The AO display name. A lane's is `propose <lane>` and a legacy file's starts with its label: loop.running_sessions reads both back."""
    if task['step'] == 'eligibility':
        return 'ticket loop eligibility answers'
    if task['step'] == 'propose':
        return f'propose {task["lane"]}'
    return f'{label(task["ticket"])}: {task["ticket"]["title"]}'[:NAME_LIMIT]


def spawn_command(task, sources, harness=None):
    """The `ao spawn` for one task. A ticket runs in its repository's AO project with its issue; a lane in the lane's project."""
    if task['step'] == 'start':
        ticket = task['ticket']
        command = [ao_command(), 'spawn', '--project', project_of(ticket['repo'], sources)]
        if ticket.get('source') == 'github':
            command += ['--issue', str(ticket['number'])]
    else:
        command = [ao_command(), 'spawn', '--project', task.get('project') or 'software-factory']
    command += ['--name', session_name(task)]
    if harness:
        command += ['--agent', harness]
    return command + ['--prompt', prompt(task)]


def todo(dispatch, running, autostart, owner):
    """The tasks to start now: none a live session already runs; for the loop's own start, only what the room leaves (eligibility takes none)."""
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


# How long one start waits in the Mac's start queue before the loop reports it as not started (bin/capacity wait exits 3).
QUEUE_MAX_WAIT = 600


def through_queue(command):
    """The start, sent through the Mac's start queue (bin/capacity wait, sf#197): it runs once the Mac has room, at least the launch
    gap after the start before it, and a launch that fails at once is queued again once. No fixed one-at-a-time."""
    project = spawn_project(command)
    return [sys.executable, str(ROOT / 'bin/capacity'), 'wait', '--project', project, '--max-wait', str(QUEUE_MAX_WAIT), '--', *command]


def spawn_project(command):
    return command[command.index('--project') + 1]


def launch(dry_run=False, owner=False, spawn=None, sessions=None, sources=None, capacity=None):
    """Starts each task that may start now as an AO session. The owner's `start <n>` (owner=True) starts its tickets at once; the loop
    starts tasks by itself only when loop.yaml `autostart.launch` is true. Every start is logged to events.jsonl."""
    dispatch = json.loads((LOOP / 'dispatch.json').read_text()) if (LOOP / 'dispatch.json').exists() else {}
    spec = load_spec()
    autostart = spec.get('autostart', {})
    if not owner and not autostart.get('launch'):
        return {'launched': [], 'would_launch': [key(t) for t in dispatch.get('tasks', [])], 'off': True}
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    sessions = ao_sessions(strict=True) if sessions is None else sessions
    running = running_sessions(sessions, sources) + [
        'eligibility' for s in sessions if s.get('displayName') == 'ticket loop eligibility answers'
    ]
    tasks = todo(dispatch, running, autostart, owner)
    skipped = [key(t) for t in dispatch.get('tasks', []) if key(t) in running]
    if dry_run:
        return {
            'launched': [],
            'would_launch': [key(t) for t in tasks],
            'already_running': skipped,
            'commands': [spawn_command(t, sources, autostart.get('harness'))[:-1] for t in tasks],
        }
    spawn = spawn or (lambda command: subprocess.run(through_queue(command), text=True, capture_output=True, cwd=ROOT))
    # The queue waits for room; `capacity` is an extra refusal before queueing (tests, or a caller that must not wait).
    capacity = capacity or (lambda project: None)
    LOOP.mkdir(parents=True, exist_ok=True)
    started, failed = [], {}
    for task in tasks:
        command = spawn_command(task, sources, autostart.get('harness'))
        refused = capacity(spawn_project(command))
        if refused:
            failed[key(task)] = refused
            continue
        done = spawn(command)
        if done.returncode == 3 and 'start queue' in (done.stderr or ''):
            failed[key(task)] = f'no room on the Mac within {QUEUE_MAX_WAIT} s: ' + done.stderr.strip()[-300:]
            continue
        if done.returncode:
            failed[key(task)] = (done.stderr or done.stdout).strip()[-300:]
            continue
        started.append(key(task))
        with open(LOOP / 'events.jsonl', 'a') as events:
            events.write(
                json.dumps(
                    {
                        'launched': key(task),
                        'by': 'owner' if owner else 'loop',
                        'session': done.stdout.strip()[-200:],
                        'at': time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
                    }
                )
                + '\n'
            )
    return {'launched': started, 'already_running': skipped, **({'failed': failed} if failed else {})}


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
