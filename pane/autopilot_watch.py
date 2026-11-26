"""Autopilot's re-arming watcher (sf#410): one process that waits on Pane's journal forever and wakes Autopilot on each item and
Session change, so Autopilot never goes blind.

Why: Autopilot's own watch (`runpane watch --as autopilot ... --until-event`, the pane-autopilot skill's Staying awake) returns
after one event and is armed again only if the agent remembers to, and Pane stops waking an idle Autopilot after three carry-ons
in a row (DRIVE_MAX_IN_A_ROW = 3, Pane main/src/services/autopilot/autopilotManager.ts:120). On 2026-11-26 both happened: the watch
drained a backlog and exited at 16:52, the carry-ons ran out, and card 8e7ffe46 (baron #105) waited 18:00-18:37 unseen.

    wake_line(event) -> str            the line typed into Autopilot's tab for one event: the kind, the item or Session, its title,
                                       and to read the item's state (`runpane autopilot waiting --json`) before saying it dropped
    lock(state_dir) -> file or None    one watcher per state dir (flock); None when another holds it
    Watcher(binary, state_dir, ...)    run(limit=None): forever, one anonymous `runpane watch --until-event` at a time from the
                                       kept cursor (state_dir/cursor.json, pane/events.py), re-armed after every event, timeout,
                                       reset or failure. Each event is typed into Autopilot's tab once (`runpane panels submit`);
                                       a failed submit leaves the cursor where it was, so the same event is tried on the next wake.
                                       While Autopilot is paused or stopped nothing is typed (Go on and Start read what waits).

The wake is a turn Pane did not start, so Pane counts the carry-ons from zero again (autopilotManager.ts:255). The watch is
anonymous (`--since`/`--epoch`, never `--as`), so it never takes over Autopilot's own `--as autopilot` cursor. The module parses on
Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import os
import subprocess
import time
from pathlib import Path

import events

KINDS = ('item.created', 'item.answered', 'session.created', 'session.archived')
HEARTBEAT_S = 60.0  # the longest one watch waits before it is armed again; an event returns it at once
RETRY_S = 15.0  # after a failed submit or an unreachable Pane, before the next try
SOURCE = '[From software-factory autopilot-watch]'  # never '[Pane · ': Pane drops its own control lines on a restart


def default_state_dir():
    return Path(os.environ.get('SF_AUTOPILOT_WATCH_DIR') or Path.home() / '.dsh/state/autopilot-watch')


def wake_line(event):
    kind = event.get('kind') or ''
    what = event.get('reason') or event.get('sessionName') or ''
    where = event.get('sessionName') or event.get('paneName') or ''
    if kind.startswith('item.'):
        subject = f'item {event.get("itemId") or "?"}' + (f' ({where})' if where else '')
        check = (
            'Read its state with `runpane autopilot waiting --json` (an answered or expired item is gone from it; its item.answered '
            'reason says why) before you say it was answered or dropped, then update your queue and carry on.'
        )
    else:
        subject = f'Session {event.get("sessionId") or "?"}' + (f' ({where})' if where else '')
        check = 'Read `runpane autopilot waiting --json` for its items and adjust your walk, then carry on.'
    what = what.rstrip()
    return f'{SOURCE} {kind}: {subject}: {what}{"" if what[-1:] in ".?!" else "."} {check}'


def lock(state_dir):
    """The watcher's lock file, held open; None when another watcher holds it."""
    import fcntl

    Path(state_dir).mkdir(parents=True, exist_ok=True)
    handle = open(Path(state_dir) / 'watch.lock', 'a+')  # noqa: SIM115 (held open while the watcher runs)
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        handle.close()
        return None
    handle.seek(0)
    handle.truncate()
    handle.write(str(os.getpid()))
    handle.flush()
    return handle


def runpane_json(binary, args, timeout=60):
    try:
        done = subprocess.run([binary, *args], capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return 1, {'why': str(failed)}
    try:
        value = json.loads(done.stdout or '{}')
    except ValueError:
        value = {}
    if not isinstance(value, dict):
        value = {}
    if done.returncode != 0 and 'why' not in value:
        value['why'] = (done.stderr or done.stdout or '').strip()[-300:]
    return done.returncode, value


class Watcher:
    def __init__(self, binary, state_dir, heartbeat=HEARTBEAT_S, retry=RETRY_S, log=None, sleep=time.sleep):
        self.binary, self.heartbeat, self.retry, self.sleep = binary, heartbeat, retry, sleep
        self.cursor = events.Cursor(Path(state_dir) / 'cursor.json')
        self.log = log or (lambda entry: None)
        self.counts = {'woken': 0, 'skipped': 0, 'failed': 0, 'heartbeats': 0, 'errors': 0}

    def autopilot(self):
        """(state, panel) of Autopilot now; ('unknown', None) when Pane cannot say."""
        code, status = runpane_json(self.binary, ['autopilot', 'status', '--json'])
        if code != 0 or not status.get('ok'):
            return 'unknown', None
        return status.get('state') or 'unknown', status.get('panelId')

    def deliver(self, event):
        """True when the event is done with (typed into Autopilot's tab, or Autopilot is paused or stopped); False to try again."""
        state, panel = self.autopilot()
        if state in ('paused', 'stopped'):
            self.counts['skipped'] += 1
            self.log({'event': event.get('kind'), 'gen': event.get('gen'), 'skipped': f'Autopilot is {state}'})
            return True
        if state != 'running' or not panel:
            self.counts['failed'] += 1
            self.log({'event': event.get('kind'), 'gen': event.get('gen'), 'failed': f'Autopilot state {state}, panel {panel}'})
            return False
        args = ['panels', 'submit', '--panel', panel, '--text', wake_line(event), '--no-expect-report', '--yes', '--json']
        code, said = runpane_json(self.binary, args)
        if code != 0 or said.get('ok') is False:
            self.counts['failed'] += 1
            self.log({'event': event.get('kind'), 'gen': event.get('gen'), 'failed': said.get('why') or said.get('blocked') or code})
            return False
        self.counts['woken'] += 1
        self.log({'event': event.get('kind'), 'gen': event.get('gen'), 'item': event.get('itemId'), 'woke': panel})
        return True

    def once(self):
        event = events.wait_one(self.binary, self.cursor, KINDS, timeout=self.heartbeat)
        kind = event.get('kind')
        if kind in ('_timeout', '_reset'):
            self.counts['heartbeats'] += 1
            return
        if kind == '_error':
            self.counts['errors'] += 1
            self.log({'error': event.get('why')})
            self.sleep(self.retry)  # Pane is unreachable: wait, never spin
            return
        if self.cursor.seen(event):
            self.cursor.mark(event)
            return
        if self.deliver(event):
            self.cursor.mark(event)
        else:
            self.sleep(self.retry)  # the cursor stays: the next wake returns this event again

    def run(self, limit=None):
        """Forever (`limit` caps the wakes, for tests). Never exits after one event."""
        wakes = 0
        while limit is None or wakes < limit:
            self.once()
            wakes += 1
        return self.counts
