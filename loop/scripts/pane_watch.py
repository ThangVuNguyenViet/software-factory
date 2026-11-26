"""One shared way for a loop to wait on Pane's events (fix/queue-keeper; for the sf-matt-* loops of fix/event-driven-loop too).

    until_event(cursor, kinds, timeout_s, runpane=None, run=subprocess.run) -> event dict, or None after `timeout_s` with no event
    Handled(path).fresh(event) -> bool    False for an event this loop already handled (same epoch, generation at or below the last)
    Handled(path).mark(event)             records it as handled

`runpane watch --until-event --json --as <cursor>` keeps a NAMED cursor in Pane, so an event that arrives while the loop is busy
waits for the next call: none is lost. The local Handled file guards the other side: a loop that crashed after Pane advanced but
before it marked an event, or two wakes for one generation, never handles the same event twice. A heartbeat is the timeout: the
watch is stopped (no line printed, so Pane's cursor has not moved) and the caller runs as if woken. Parses on Python 3.9.
"""

import json
import os
import subprocess
import time
from pathlib import Path

DEFAULT_KINDS = ('pr.merged', 'agent.report', 'agent.blocked', 'panel.exited', 'pane.gone')


def runpane_bin():
    return os.environ.get('SF_RUNPANE') or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def watch_command(cursor, kinds=DEFAULT_KINDS, runpane=None):
    return [runpane or runpane_bin(), 'watch', '--until-event', '--json', '--as', cursor, '--kinds', ','.join(kinds)]


def parse(out):
    """The event in `runpane watch --until-event --json` output: its last JSON object with a `kind` other than `_reset`."""
    found = None
    for line in (out or '').splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get('kind') and entry['kind'] != '_reset':
            found = entry
    return found


def until_event(cursor, kinds=DEFAULT_KINDS, timeout_s=600, runpane=None, run=subprocess.run, sleep=time.sleep):
    """Waits for one event of `kinds` on the named cursor. None on the heartbeat (nothing came in `timeout_s`) or when Pane cannot
    be reached; then it first waits out the rest of the heartbeat, so a lost Pane neither stops a loop nor spins it."""
    began = time.monotonic()
    try:
        done = run(watch_command(cursor, kinds, runpane), capture_output=True, text=True, timeout=timeout_s, check=False)
    except subprocess.TimeoutExpired:
        return None
    except OSError:
        done = None
    event = parse(done.stdout) if done is not None and done.returncode == 0 else None
    if event is None:
        sleep(max(0.0, timeout_s - (time.monotonic() - began)))
    return event


class Handled:
    """The last event generation a loop handled, per Pane journal epoch."""

    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def fresh(self, event):
        if not event or event.get('gen') is None:
            return bool(event)
        last = self.load()
        return last.get('epoch') != event.get('epoch') or int(event['gen']) > int(last.get('gen', -1))

    def mark(self, event):
        if not event or event.get('gen') is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps({'epoch': event.get('epoch'), 'gen': int(event['gen']), 'kind': event.get('kind')}) + '\n')
