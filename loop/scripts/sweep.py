#!/usr/bin/env python3
"""Finds the tickets that could start now, checks each is still worth starting (eligibility.py) and ranks them. Edits no ticket.

A ticket the eligibility check finds done, replaced, parked by loop.yaml's `autostart.park`, gone or old is proposed to close, with its
reasons; the rest stay in the proposal, then `park` holds back what matches it.

stdin:  {"state": {"event": str}}
The loop starts nothing: work runs in Orca workers GOD starts and counts (bin/queue.mjs), so nothing counts as running here.

stdout: {"proposal": str, "stale": str, "parked": str, "running": str, "queue_state": str, "to_close": str, "not_checked": str}   (JSON lists)
"""
import json

from eligibility import CACHE, PENDING, eligibility, load_json, repo_roots, save_json
from loop import SOURCES, every_ticket, finish, load_spec, not_running, parked, proposal, pull_requests, state, sweep

state()
spec = load_spec()
every = every_ticket()
# GOD owns the launches (owner, 2026-12-03): its bin/queue.mjs holds a start on its spawn gate (memory, CPU, disk; no worker count
# since 2026-12-04 unless autostart.max_running is set; a held Mac start spills to brother-vm when the VM has room, libexec/spill.py), and drops a second start of a running ticket. The loop has no cheap view of Orca's workers, so it counts none.
running = []
fresh, stale = proposal(sweep(every, len(running))['startable'], pull_requests())
cache, pending = load_json(CACHE), load_json(PENDING)
fresh, stale, to_close, not_checked = eligibility(fresh, stale, every, running, spec, repo_roots(json.loads(SOURCES.read_text())),
                                                  cache=cache, pending=pending)
save_json(cache, CACHE)
save_json(pending, PENDING)
fresh, held = parked(not_running(fresh, running), spec.get('autostart', {}).get('park'))
finish(proposal=json.dumps(fresh), stale=json.dumps(stale), parked=json.dumps(held), running=json.dumps(running),
       queue_state='proposal' if fresh else 'empty', to_close=json.dumps(to_close), not_checked=json.dumps(not_checked))
