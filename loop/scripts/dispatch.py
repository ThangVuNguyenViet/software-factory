#!/usr/bin/env python3
"""Writes the proposal and the tasks the loop starts by itself to plans/reports/loop/dispatch.json, which GOD's router reads
(list_warm_workers -> ticket_starts) and starts through its queue. No model.
The tasks fill the room loop.yaml's `autostart` leaves: ready tickets one lane at a time, then a `propose` task for a lane with nothing to do.
Eligibility questions the decision model paused for the agent become one `eligibility` task, which needs no worktree and takes no room.

stdin:  {"state": {"proposal": str, "stale": str, "parked": str, "running": str, "to_close": str, "not_checked": str}}
stdout: {"dispatch": str}   (the file: plans/reports/loop/dispatch.json)
"""
import json

from eligibility import PENDING, load_json
from loop import ROOT, autostart_tasks, finish, load_spec, state

current = state()
spec = load_spec()
proposed, running = json.loads(current['proposal']), json.loads(current['running'])
tasks = autostart_tasks(proposed, running, spec.get('autostart', {}), spec['agent'])
pending = load_json(PENDING)
if pending:
    tasks.append({'step': 'eligibility', 'template': spec['agent']['eligibility']['template'], 'pending': pending})
target = ROOT / 'plans/reports/loop/dispatch.json'
target.parent.mkdir(parents=True, exist_ok=True)
target.write_text(json.dumps({'proposal': proposed, 'stale': json.loads(current['stale']), 'parked': json.loads(current['parked']),
                              'running': running, 'to_close': json.loads(current.get('to_close', '[]')),
                              'not_checked': json.loads(current.get('not_checked', '[]')), 'tasks': tasks}, indent=2) + '\n')
finish(dispatch=str(target))
