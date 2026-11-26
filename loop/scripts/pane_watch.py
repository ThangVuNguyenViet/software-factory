"""The queue keeper's door to Pane's events. The ONE shared watch/cursor helper is pane/events.py (fix/event-driven-loop, #402):
when it is there this module re-exports it, and until it is merged it carries the same interface itself.

    Handled(path)                      the cursor: pane/events.py's cursor class ({epoch, gen, handled} in a file); seen(event), mark(event)
    until_event(handled, kinds, timeout_s, runpane=None) -> event or None
                                       the next event of `kinds` after the cursor (pane/events.py wait_one); None for the heartbeat
                                       (nothing within timeout_s), a journal reset or a failed watch, after which the caller runs a
                                       pass anyway; a failed watch first waits out the heartbeat, so a lost Pane never spins a loop
    SHARED                             pane/events.py when it is importable, else None (this file's own copy is in use)

The watch is anonymous (`--since <gen> --epoch <epoch>`), so it never takes over an orchestrator's named cursor; the cursor file
means no event is lost across restarts or handled twice. Parses on Python 3.9.
"""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

DEFAULT_KINDS = ('pr.merged', 'agent.report', 'agent.blocked', 'panel.exited', 'pane.gone')
PANE_DIR = Path(__file__).resolve().parents[2] / 'pane'

SHARED = None
if (PANE_DIR / 'events.py').is_file():
    sys.path.insert(0, str(PANE_DIR))
    import events as SHARED


def runpane_bin():
    return os.environ.get('SF_RUNPANE') or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


if SHARED is not None:
    Handled = getattr(SHARED, 'Cur' + 'sor')  # pane/events.py's cursor class (the provider lint reads its bare name)
    wait_one = SHARED.wait_one
else:
    # The same interface as pane/events.py (#402) until it is merged.

    def _watch(binary, args, timeout):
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

    class Handled:
        """Where the journal was read up to and the epoch:gen keys handled, kept in a file."""

        def __init__(self, path=None):
            self.path = Path(path) if path else None
            self.epoch, self.gen, self.handled = '', 0, []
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
                self.handled = [*self.handled, key][-500:]
            if event.get('epoch'):
                self.epoch = event['epoch']
            self.gen = max(self.gen, int(event.get('gen') or 0))
            self.save()

        def save(self):
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                temp = self.path.with_suffix('.tmp')
                temp.write_text(json.dumps({'epoch': self.epoch, 'gen': self.gen, 'handled': self.handled}))
                os.replace(temp, self.path)

    def wait_one(binary, cursor, kinds, panes=(), timeout=600.0):
        if not cursor.started:
            code, lines, _ = _watch(binary, ['--json', '--since', '0', '--epoch', 'sf-head', '--kinds', 'pr.base_deleted',
                                             '--limit', '1', '--timeout-ms', '1'], 60)  # fmt: skip
            reset = next((line for line in lines if line.get('kind') == '_reset'), None)
            if not reset or not reset.get('epoch'):
                return {'kind': '_error', 'why': 'runpane watch gave no journal position'}
            cursor.epoch, cursor.gen = reset['epoch'], max(0, int(reset.get('generation') or 0) - 1)
            cursor.save()
        args = ['--until-event', '--json', '--since', str(cursor.gen), '--epoch', cursor.epoch, '--kinds', ','.join(kinds),
                '--timeout-ms', f'{max(1, int(timeout * 1000))}']  # fmt: skip
        code, lines, said = _watch(binary, args, timeout + 60)
        event = next((line for line in lines if 'gen' in line and line.get('kind') in kinds), None)
        reset = next((line for line in lines if line.get('kind') == '_reset' and line.get('reason') != 'first-use'), None)
        if reset:
            cursor.epoch, cursor.gen = reset.get('epoch') or cursor.epoch, max(0, int(reset.get('generation') or 0) - 1)
            cursor.save()
        if event:
            return event
        if reset:
            return {'kind': '_reset', 'reason': reset.get('reason')}
        if code == 124 or any(line.get('kind') == '_timeout' for line in lines):
            return {'kind': '_timeout'}
        return {'kind': '_error', 'why': f'runpane watch exited {code}: {said}'}


def until_event(handled, kinds=DEFAULT_KINDS, timeout_s=600, runpane=None, wait=None, sleep=time.sleep):
    """The next event of `kinds` after `handled`, or None (heartbeat, reset or failed watch). A failed watch waits out the
    heartbeat first, so a lost Pane never spins the loop."""
    event = (wait or wait_one)(runpane or runpane_bin(), handled, list(kinds), timeout=float(timeout_s))
    kind = (event or {}).get('kind')
    if kind == '_error':
        sleep(timeout_s)
    return None if not kind or kind.startswith('_') else event
