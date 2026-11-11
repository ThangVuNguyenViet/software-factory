#!/usr/bin/env python3
"""Finds the tickets that could start now, checks each is still worth starting (eligibility.py) and ranks them. Edits no ticket.

A ticket the eligibility check finds done, replaced, parked by loop.yaml's `autostart.park`, gone or old is proposed to close, with its
reasons; the rest stay in the proposal, then `park` holds back what matches it.

stdin:  {"state": {"event": str}}
Work AO runs (`ao session ls --json`) counts against the room and leaves the proposal: a ticket with a live session is taken. AO that cannot
be read counts as nothing running, and launch.py reads it again, strictly, before it starts anything.

stdout: {"proposal": str, "stale": str, "parked": str, "running": str, "queue_state": str, "to_close": str, "not_checked": str}   (JSON lists)
"""
import json

from eligibility import CACHE, PENDING, eligibility, load_json, repo_roots, save_json
from loop import SOURCES, ao_sessions, every_ticket, finish, load_spec, not_running, parked, proposal, pull_requests, running_sessions, state, sweep

state()
spec = load_spec()
every = every_ticket()
running = running_sessions(ao_sessions(), json.loads(SOURCES.read_text()), every)
fresh, stale = proposal(sweep(every, len(running))['startable'], pull_requests())
cache, pending = load_json(CACHE), load_json(PENDING)
fresh, stale, to_close, not_checked = eligibility(fresh, stale, every, running, spec, repo_roots(json.loads(SOURCES.read_text())),
                                                  cache=cache, pending=pending)
save_json(cache, CACHE)
save_json(pending, PENDING)
fresh, held = parked(not_running(fresh, running), spec.get('autostart', {}).get('park'))
finish(proposal=json.dumps(fresh), stale=json.dumps(stale), parked=json.dumps(held), running=json.dumps(running),
       queue_state='proposal' if fresh else 'empty', to_close=json.dumps(to_close), not_checked=json.dumps(not_checked))
