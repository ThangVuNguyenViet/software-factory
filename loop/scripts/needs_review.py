#!/usr/bin/env python3
"""Writes the owner's single list: review pages to approve, what the ship scripts said about each PR (the ledger's notes, in place of PR
comments), tickets waiting on them, what is running, what starts next, what the loop proposes to close and what is parked. Each ticket ready to start is its GitHub link, with what it lacks before `start <n>` (bin/sdlc check
--gate start).

stdin:  {"state": {"proposal": str, "stale": str, "parked": str, "running": str, "to_close": str, "not_checked": str}}
stdout: {"review": str}   (the list's file)
"""
import json

import ledger
from eligibility import PENDING, load_json
from loop import (ROOT, every_ticket, finish, load_spec, page_repo, pending_pages, pr_ready, pull_requests, review_list, start_gaps,
                  state)

current = state()
target = ROOT / 'plans/reports/loop/needs-review.md'
target.parent.mkdir(parents=True, exist_ok=True)
room = load_spec().get('autostart', {}).get('max_running')
proposed = json.loads(current['proposal'])
pulls = pull_requests()
target.write_text(review_list(every_ticket(), pending_pages(pulls=pulls, ready=lambda folder, pr, page: pr_ready(page_repo(folder), pr, page)), proposed, json.loads(current['stale']),
                              json.loads(current['parked']), json.loads(current['running']), room,
                              json.loads(current.get('to_close', '[]')), json.loads(current.get('not_checked', '[]')),
                              len(load_json(PENDING)), start_gaps(proposed), notes=ledger.notes()))
finish(review=str(target))
