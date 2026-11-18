#!/usr/bin/env python3
"""Runs one event of the ticket loop (loop.yaml): its `run` steps in order, each a script, with no model.

  python3 loop/scripts/run_loop.py --event merge
  python3 loop/scripts/run_loop.py --start 469 hackathon#471
  python3 loop/scripts/run_loop.py --start 469 --dry-run
  python3 loop/scripts/run_loop.py --close 412 software-factory#40

An event starts nothing: it writes the ranked proposal to plans/reports/loop/needs-review.md and dispatch.json and prints the final state as JSON.
`--start` is the owner's `start <n>` answer: it writes a `start` task to dispatch.json for just those tickets and starts each through the
harness in use (launch.py, harness.py), skipping a ticket that already runs. A harness that cannot be reached starts nothing and says so.
`--close` is the owner's `close <n>` answer: it closes those issues, only among the ones the last event proposed to close, with its reason.
"""
import argparse
import json
import os
import subprocess
import sys

from loop import ISSUE_URL, ROOT, SKILL, SOURCES, every_ticket, load_spec, on_github, pull_requests, start_tasks


def run_event(event, spec=None, start=None):
    spec = spec or load_spec()
    if event not in spec['events']:
        raise SystemExit(f"run_loop: unknown event {event!r}; known: {', '.join(spec['events'])}")
    current = {'event': event, **(start or {})}
    for name in spec['events'][event]:
        step = spec['run'][name]
        done = subprocess.run([sys.executable, str(SKILL / step['script'])], input=json.dumps({'state': current}), text=True,
                              capture_output=True, cwd=SKILL / 'scripts')
        if done.returncode:
            raise SystemExit(f"run_loop: step {name} failed: {(done.stderr or done.stdout).strip()[-600:]}")
        added = json.loads(done.stdout)
        missing = [key for key in step['adds'] if key not in added]
        if missing:
            raise SystemExit(f"run_loop: step {name} did not add {', '.join(missing)}")
        current.update(added)
    return current


def start(wanted, dry_run=False, launch=None, check=None):
    """The owner's `start <n>`: the start tasks for just those tickets, started through the harness now."""
    tasks = start_tasks(wanted, every_ticket(), load_spec()['agent'], pull_requests())
    target = ROOT / 'plans/reports/loop/dispatch.json'
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({'tasks': tasks}, indent=2) + '\n')
    if launch is None:
        from launch import launch
    return {'dispatch': str(target), 'started': [t['ticket']['number'] for t in tasks], 'left_out': left_out([t['ticket'] for t in tasks], check),
            'launch': launch(dry_run=dry_run, owner=True)}


def left_out(tickets, run=None):
    """{ticket: the `Left out of <case>` block bin/sdlc-check --gate start prints}: the brief lines of its use case that no open ticket
    covers and the owner has not parked (sf#205), so the owner sees what starting it leaves out."""
    run = run or (lambda repo, n: subprocess.run([sys.executable, str(ROOT / 'bin/sdlc-check'), '--gate', 'start', '--repo', repo, '--ticket', n],
                                                  capture_output=True, text=True, check=False).stdout)
    out = {}
    for ticket in tickets:
        found = ISSUE_URL.search(ticket.get('path') or '') if ticket.get('source') == 'github' else None
        if found:
            said = run(found.group(1), found.group(2))
            block = said[said.index('Left out of '):].rstrip() if 'Left out of ' in said else ''
            if block:
                out[f"{ticket.get('repo')}#{ticket.get('number')}"] = block
    return out


def close(wanted, dispatch=None, sources=None, gh=None):
    """Closes the issues the owner named, each with a comment giving the reason the loop proposed. Only a ticket in the last event's
    Propose to close list can close this way; a legacy ticket file closes through the issue that carries it, never here."""
    dispatch = json.loads((ROOT / 'plans/reports/loop/dispatch.json').read_text()) if dispatch is None else dispatch
    sources = json.loads(SOURCES.read_text()) if sources is None else sources
    gh = gh or (lambda *args: subprocess.run(['gh', *args], text=True, capture_output=True, cwd=ROOT))
    proposed = dispatch.get('to_close', [])
    closed = []
    for name in wanted:
        repo, _, number = name.rpartition('#')
        found = [i for i in proposed if i['ticket'].get('source') == 'github' and str(i['ticket']['number']) == number and repo in ('', i['ticket']['repo'])]
        if len(found) != 1:
            raise SystemExit(f"run_loop: {name} cannot close: {'more than one proposed ticket has that number; name it as <repo>#<number>' if found else 'it is not an issue the loop proposed to close'}")
        ticket = found[0]['ticket']
        where = on_github(sources.get(ticket['repo'], {}))
        if not where:
            raise SystemExit(f"run_loop: {name} cannot close: its repository {ticket['repo']} is not on GitHub")
        args = ['issue', 'close', str(ticket['number']), '--reason', 'not planned', '--comment',
                f"Closed on the owner's `close` reply. The ticket loop proposed it: {found[0]['reason']}"]
        done = gh(*args, '--repo', '/'.join(where)) if '{' not in where[0] else gh(*args)
        if done.returncode:
            raise SystemExit(f"run_loop: closing {name} failed: {(done.stderr or done.stdout).strip()[-300:]}")
        closed.append(f"{ticket['repo']}#{ticket['number']}")
    return {'closed': closed}


def with_yaml(script=__file__):
    """loop.yaml needs PyYAML, which the system Python lacks. Without it, run again under uv, which brings it. Steps inherit that Python."""
    try:
        import yaml  # noqa: F401
    except ImportError:
        if os.environ.get('LOOP_UNDER_UV'):
            raise SystemExit('run_loop: PyYAML is missing even under uv')
        try:
            os.execvpe('uv', ['uv', 'run', '-q', '--no-project', '--with', 'pyyaml', 'python', script, *sys.argv[1:]], {**os.environ, 'LOOP_UNDER_UV': '1'})
        except FileNotFoundError:
            raise SystemExit('run_loop: needs PyYAML or uv; neither is installed')


if __name__ == '__main__':
    with_yaml()
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--event')
    action.add_argument('--start', nargs='+', metavar='TICKET')
    action.add_argument('--close', nargs='+', metavar='TICKET')
    parser.add_argument('--dry-run', action='store_true', help='with --start: say what the harness would be asked to start, start nothing')
    args = parser.parse_args()
    print(json.dumps(run_event(args.event) if args.event else start(args.start, args.dry_run) if args.start else close(args.close), indent=2))
