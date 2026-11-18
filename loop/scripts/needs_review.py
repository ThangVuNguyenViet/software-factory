#!/usr/bin/env python3
"""Writes the owner's single list: review pages to approve, what the ship scripts said about each PR (the ledger's notes, in place of PR
comments), tickets waiting on them, what is running, what starts next, what the loop proposes to close and what is parked. Each ticket ready to start is its GitHub link, with what it lacks before `start <n>` (bin/sdlc-check
--gate start). Every open PR whose ticket is closed, or was carried by another merged PR, is listed to close instead of rebase.

stdin:  {"state": {"proposal": str, "stale": str, "parked": str, "running": str, "to_close": str, "not_checked": str}}
stdout: {"review": str}   (the list's file)
"""
import json

import ledger
from eligibility import PENDING, load_json
from loop import (ROOT, SOURCES, every_ticket, finish, issue_reader, load_spec, page_repo, pending_pages, pr_ready, pull_requests, review_list,
                  start_gaps, state, superseded)

current = state()
target = ROOT / 'plans/reports/loop/needs-review.md'
target.parent.mkdir(parents=True, exist_ok=True)
room = load_spec().get('autostart', {}).get('max_running')
proposed = json.loads(current['proposal'])
pulls = pull_requests()
target.write_text(review_list(every_ticket(), pending_pages(pulls=pulls, ready=lambda folder, pr, page: pr_ready(page_repo(folder), pr, page)), proposed, json.loads(current['stale']),
                              json.loads(current['parked']), json.loads(current['running']), room,
                              json.loads(current.get('to_close', '[]')), json.loads(current.get('not_checked', '[]')),
                              len(load_json(PENDING)), start_gaps(proposed), notes=ledger.notes(),
                              superseded_pulls=superseded(pulls, issue_reader(json.loads(SOURCES.read_text())))))
finish(review=str(target))
