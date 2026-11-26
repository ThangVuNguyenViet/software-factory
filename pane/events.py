"""Pane's daemon events for software-factory's loops (sf-matt-pocock, sf-matt-ticket): one shared place that waits on
`runpane watch`, keeps the cursor, and hands each event to its step once. No loop of ours polls on a timer; a heartbeat
remains only as a fallback, and is labelled so wherever it shows.

    Cursor(path)                       {epoch, gen, handled}: where the journal was read up to, kept in a file so a restarted
                                       loop carries on from there (`--since gen --epoch epoch`) and loses no event
    head(binary) -> (epoch, gen)       the journal's position now: a new cursor starts here, before the work it waits on starts
    wait_one(binary, cursor, kinds, panes=(), timeout=...) -> event
                                       one event after the cursor (`runpane watch --until-event --json`), or a pseudo event:
                                       {'kind': '_timeout'} (nothing within timeout: the heartbeat), {'kind': '_reset', ...}
                                       (the journal was reset or cut; the cursor follows it), {'kind': '_error', 'why': ...}
    Dispatcher(cursor, routes, ...)    maps event kinds to handlers; run(until) loops until `until()` is true. An event whose
                                       epoch:gen was handled already is skipped (a restart, or a reset that replays), so each
                                       event starts its step once. A timeout, a reset or a failed watch runs `heartbeat`, the
                                       fallback, and is counted apart from the events.

For a loop that keeps a NAMED cursor in Pane (the queue keeper, loop/scripts/keeper.py):

    until_event(cursor_name, kinds, timeout_s, runpane=None, run=subprocess.run, sleep=time.sleep) -> event, or None
                                       one event on Pane's named cursor (`--until-event --as <name>`); None on the heartbeat or
                                       when Pane cannot be reached, after waiting out the rest of the heartbeat (never spins)
    Handled(path).fresh(event) / .mark(event)
                                       the last epoch:gen a loop handled, so one event is never handled twice

The dispatcher's watch is anonymous (`--since`, never `--as`), so it never takes over an orchestrator's named cursor. Kinds used here:
agent.report, agent.blocked, agent.report.missing, panel.exited, pane.gone, pr.merged, pr.checks, pr.conflicted, and for a card's
answer item.answered (the only item kind the daemon takes besides item.created). The module parses on Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import os
import subprocess
import time
from pathlib import Path

HANDLED_KEPT = 500  # handled epoch:gen keys kept in the cursor file; older ones are below gen and never come back
NO_SUCH_KIND = 'pr.base_deleted'  # a kind asked for only to read the journal's head; whatever it matches is ignored


def call(binary, args, timeout):
    """`runpane watch ...` as (exit code, the JSON lines it printed). A missing binary or a hung call is exit 127 or 1, never a crash."""
    try:
        done = subprocess.run([binary, 'watch', *args], capture_output=True, text=True, check=False, timeout=timeout)
    except FileNotFoundError as missing:
        return 127, [], str(missing)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return 1, [], str(failed)
    lines = []
    for line in (done.stdout or '').splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if isinstance(value, dict):
            lines.append(value)
    return done.returncode, lines, (done.stderr or done.stdout or '').strip()[-300:]


class Cursor:
    """Where the journal was read up to. `path` None keeps it in memory only (a card's one wait)."""

    def __init__(self, path=None, epoch='', gen=0, handled=()):
        self.path = Path(path) if path else None
        self.epoch, self.gen, self.handled = epoch, gen, list(handled)
        if self.path and self.path.is_file():
            try:
                kept = json.loads(self.path.read_text())
                self.epoch, self.gen, self.handled = kept.get('epoch') or '', int(kept.get('gen') or 0), list(kept.get('handled') or [])
            except ValueError:
                pass

    @property
    def started(self):
        return bool(self.epoch)

    def key(self, event):
        return f'{event.get("epoch") or self.epoch}:{event.get("gen")}'

    def seen(self, event):
        return self.key(event) in self.handled

    def mark(self, event):
        key = self.key(event)
        if key not in self.handled:
            self.handled = [*self.handled, key][-HANDLED_KEPT:]
        if event.get('epoch'):
            self.epoch = event['epoch']
        self.gen = max(self.gen, int(event.get('gen') or 0))
        self.save()

    def follow_reset(self, reset):
        """The journal was reset or cut: carry on from where it says, one back, so the entry at its generation is read too
        (a replay of a handled one is skipped by its key)."""
        self.epoch = reset.get('epoch') or self.epoch
        self.gen = max(0, int(reset.get('generation') or 0) - 1)
        self.save()

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temp = self.path.with_suffix('.tmp')
            temp.write_text(json.dumps({'epoch': self.epoch, 'gen': self.gen, 'handled': self.handled}))
            os.replace(temp, self.path)


def head(binary):
    """(epoch, gen) of the journal now, or None when the watch cannot be read. An unknown epoch makes the daemon say where it is."""
    code, lines, _ = call(binary, ['--json', '--since', '0', '--epoch', 'sf-head', '--kinds', NO_SUCH_KIND, '--limit', '1',
                                   '--timeout-ms', '1'], timeout=60)  # fmt: skip
    reset = next((line for line in lines if line.get('kind') == '_reset'), None)
    if code not in (0, 124) or not reset or not reset.get('epoch'):
        return None
    return reset['epoch'], int(reset.get('generation') or 0)


def start(binary, cursor):
    """A new cursor starts at the journal's head; a kept one carries on. False when the watch cannot be read."""
    if cursor.started:
        return True
    found = head(binary)
    if not found:
        return False
    cursor.epoch, cursor.gen = found[0], max(0, found[1] - 1)
    cursor.save()
    return True


def wait_one(binary, cursor, kinds, panes=(), timeout=600.0):
    """The next event of `kinds` after the cursor (of `panes` only, when given), or a pseudo event: _timeout, _reset or _error."""
    if not cursor.started and not start(binary, cursor):
        return {'kind': '_error', 'why': 'runpane watch gave no journal position'}
    args = ['--until-event', '--json', '--since', str(cursor.gen), '--epoch', cursor.epoch, '--kinds', ','.join(kinds),
            '--timeout-ms', f'{max(1, int(timeout * 1000))}']  # fmt: skip
    for pane in panes:
        args += ['--pane', pane]
    code, lines, said = call(binary, args, timeout=timeout + 60)
    event = next((line for line in lines if 'gen' in line and line.get('kind') in kinds), None)
    reset = next((line for line in lines if line.get('kind') == '_reset'), None)
    if reset and reset.get('reason') != 'first-use':
        cursor.follow_reset(reset)
    if event:
        return event
    if reset and reset.get('reason') != 'first-use':
        return {'kind': '_reset', 'reason': reset.get('reason'), 'generation': reset.get('generation')}
    if code == 124 or any(line.get('kind') == '_timeout' for line in lines):
        return {'kind': '_timeout'}
    return {'kind': '_error', 'why': f'runpane watch exited {code}: {said}'}


class Dispatcher:
    """Hands each event to its route once; a timeout, a reset or a failed watch runs the heartbeat (the fallback)."""

    def __init__(self, cursor, routes, *, wait, heartbeat, log=None, fallback_sleep=0.0, sleep=time.sleep):
        self.cursor, self.routes, self.wait, self.heartbeat = cursor, routes, wait, heartbeat
        self.log, self.fallback_sleep, self.sleep = log, fallback_sleep, sleep
        self.counts = {'events': 0, 'duplicates': 0, 'heartbeats': 0, 'errors': 0, 'ignored': 0}

    def note(self, **entry):
        if self.log:
            self.log(entry)

    def once(self):
        """One wake: one event handled, or one heartbeat."""
        event = self.wait()
        kind = event.get('kind')
        if kind in ('_timeout', '_reset', '_error'):
            self.counts['errors' if kind == '_error' else 'heartbeats'] += 1
            if kind == '_error' and self.fallback_sleep:
                self.sleep(self.fallback_sleep)  # the watch failed: wait the fallback heartbeat, never spin
            self.note(wake='heartbeat (fallback)', why=kind[1:], detail=event.get('why') or event.get('reason') or '')
            self.heartbeat(kind[1:])
            return
        if self.cursor.seen(event):
            self.counts['duplicates'] += 1
            self.note(wake=kind, gen=event.get('gen'), handled='already')
            self.cursor.mark(event)
            return
        route = self.routes.get(kind)
        if route is None:
            self.counts['ignored'] += 1
        else:
            self.counts['events'] += 1
            said = route(event)
            self.note(wake=kind, gen=event.get('gen'), pane=event.get('paneId'), handled=said or 'done')
        self.cursor.mark(event)

    def run(self, until, limit=None):
        """Wakes until `until()` is true (checked before each wait). `limit` caps the wakes (tests)."""
        wakes = 0
        while not until():
            if limit is not None and wakes >= limit:
                break
            self.once()
            wakes += 1
        return self.counts


# The named-cursor wait (the queue keeper's API, fix/queue-keeper) ------------------------------------------------------------------

DEFAULT_KINDS = ('pr.merged', 'agent.report', 'agent.blocked', 'panel.exited', 'pane.gone')


def runpane_bin():
    return os.environ.get('SF_RUNPANE') or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def watch_command(cursor, kinds=DEFAULT_KINDS, runpane=None):
    return [runpane or runpane_bin(), 'watch', '--until-event', '--json', '--as', cursor, '--kinds', ','.join(kinds)]


def parse(out):
    """The event in `runpane watch --until-event --json` output: its last JSON object with a kind other than `_reset`."""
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
    """One event of `kinds` on Pane's named cursor `cursor`. None on the heartbeat (nothing in `timeout_s`) or when Pane cannot be
    reached; then it first waits out the rest of the heartbeat, so a lost Pane neither stops a loop nor spins it."""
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
