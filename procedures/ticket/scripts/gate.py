"""The project's full gate, `ship gate`, on the head. Under ship.json gateMode train it does not run here: the head waits for `ship
train`, which posts local/gate on it, and the page says so. Never an agent. Only a gate that ran on this head and recorded a failed step
ends the round as failed; a gate that could not run (no gate.json for this head) fails the step, so the run pauses for a retry."""

import json
import sys
from pathlib import Path

from common import answer, git, ship, state

report = Path(state()['report'])
done = ship('gate', '--report', str(report), check=False)
path = report / 'gate.json'
gate = json.loads(path.read_text()) if path.exists() else {}
if gate.get('commit') and gate['commit'] != git('rev-parse', 'HEAD'):
    gate = {}
if not gate:
    sys.exit(f'ship gate wrote no result for this head (exit {done.returncode}):\n{(done.stdout + done.stderr).strip()[-3000:]}')
if done.returncode == 0:
    answer(gate_result='train' if gate.get('trainWaiting') else 'passed')
else:
    answer(gate_result='failed')
