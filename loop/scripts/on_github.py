#!/usr/bin/env python3
"""Runs the loop when GitHub says something happened, with no timer and no model (owner, 2026-11-07: "I hate polling. I want event-driven").

Whatever delivers a GitHub event to the Mac runs this script:

  python3 loop/scripts/on_github.py --event merge --repo OWNER/NAME --pr N   # a PR merged
  python3 loop/scripts/on_github.py --event ci      # a check run finished
  python3 loop/scripts/on_github.py --event ticket  # an issue was labelled, closed or reopened
  python3 loop/scripts/on_github.py --event done    # a worker session ended

A merge in any repository reaches this script from the main software-factory checkout, so the one loop runs whichever repository merged
(loop/scripts/merge_event.py): the terminal ship command and the Merge button fire it after their merge; a merge made any other way
reaches the PR's Pane as the `pr.merged` event of its watch (`runpane pr watch`, sf#343; no GitHub Actions since 2026-11-13), which
`merge_event.py follow` turns into this event; the batch merge (pane/steps/matt-batch merge) fires it for each PR it merges. The first
to run it runs the loop; a second event for the same merge only acknowledges (ledger.loop_ran).

A merge is the owner's ship: after_merge.py records it beside the branch's ship review and removes the branch's worktree when nothing would
be lost, so no agent turn follows a merge.

It fast-forwards this checkout to origin/main, logs the event to this checkout's events.jsonl, runs the loop, then hands the tasks that have
room to launch.py, which starts them through the harness in use (harness.py) and starts nothing while loop.yaml says
`autostart.launch: false`. A harness that cannot be reached leaves one line in the merge-events log and the run proposes only. It posts nothing on GitHub (owner, 2026-11-14): what can start is proposed
in the agent chat from plans/reports/loop/needs-review.md, and the after-merge notes (reviewed commit, worktree) go to the printed outcome
and the merge-events log. `--event done` is a worker session that ended, so room and blockers are read again. Nothing here asks GitHub on
a schedule. One event runs at a time: two repositories can merge at once.
"""

import argparse
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

import ledger
import merge_event
from after_merge import after_merge, merge_lines
from loop import ROOT

HERE = Path(__file__).resolve().parent
LOOP = ROOT / 'plans/reports/loop'
# A ticket that changes is read like a merge: blockers and the queue change. `done` is a worker ending (launch.py), so room frees up.
EVENTS = {'merge': 'merge', 'ci': 'ci', 'ticket': 'merge', 'done': 'thread-done'}


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], text=True, capture_output=True)


def handle(event, repo=None, pr=None):
    # One loop run per merge (sf#165): the ship command, the Merge button and a Pane's pr.merged reaction can each fire the
    # same merge; the first runs the loop, the others only acknowledge.
    if event == 'merge' and repo and pr and ledger.loop_ran(repo, pr):
        return {'event': event, 'repo': repo, 'pr': pr, 'already': ledger.loop_ran(repo, pr)}
    git('fetch', '-q', 'origin', 'main')
    git('merge', '-q', '--ff-only', 'origin/main')  # keeps the loop's own code current; a checkout that cannot fast-forward stays as it is
    LOOP.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    with open(LOOP / 'events.jsonl', 'a') as events:
        events.write(json.dumps({'event': event, 'from': 'github', 'repo': repo, 'pr': pr, 'at': stamp}) + '\n')
    # A merge is the owner's ship: record it and free its worktree first, so the loop counts the room it leaves.
    merged = after_merge(repo, pr) if event == 'merge' and repo and pr else None
    # The repository's own release step (ticket-sources.json `on_merge`, sf#174), detached: CareHub sends main's commit to its VM to be built.
    released = merge_event.on_merge(repo) if event == 'merge' and repo and pr else None
    ran = subprocess.run([sys.executable, str(HERE / 'run_loop.py'), '--event', EVENTS[event]], text=True, capture_output=True, cwd=ROOT)
    if ran.returncode:
        return {'event': event, 'after_merge': merged, 'loop_failed': (ran.stderr or ran.stdout).strip()[-600:]}
    result = {'event': event, 'after_merge': merged, 'on_merge': released}
    if merged is not None:
        result['merge_notes'] = merge_lines(merged)
    if event == 'merge' and repo and pr:
        try:
            dispatched = json.loads((LOOP / 'dispatch.json').read_text())
        except (OSError, ValueError):
            dispatched = {}
        # bin/sdlc check reads this record for the merge and startable stages, in place of the old PR comment.
        ledger.record_loop_ran(
            repo,
            pr,
            notes=result.get('merge_notes', []),
            proposal=len(dispatched.get('proposal', [])),
            to_close=len(dispatched.get('to_close', [])),
        )
    out = subprocess.run([sys.executable, str(HERE / 'launch.py')], text=True, capture_output=True, cwd=ROOT)
    result['launched'] = json.loads(out.stdout) if out.returncode == 0 else {'error': (out.stderr or out.stdout)[-600:]}
    note = result['launched'].pop('note', None)
    if note:
        print(note, file=sys.stderr)  # merge_event.py sends stderr to the merge-events log: this one line, and the outcome without it
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--event', required=True, choices=sorted(EVENTS))
    parser.add_argument('--repo', help='OWNER/NAME of the repository the event came from')
    parser.add_argument('--pr', help='the PR the event is about; a merge records it (after_merge.py) and runs the loop once for it')
    args = parser.parse_args()
    LOOP.mkdir(parents=True, exist_ok=True)
    with open(LOOP / '.event.lock', 'w') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        outcome = handle(args.event, args.repo, args.pr)
    print(json.dumps(outcome, indent=2))
    sys.exit(1 if 'loop_failed' in outcome else 0)
