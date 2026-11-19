"""The project's full gate, `ship gate`, on the head. Under ship.json gateMode train it does not run here: the head waits for `ship
train`, which posts local/gate on it, and the page says so. Never an agent."""

import json
from pathlib import Path

from common import answer, ship, state

report = Path(state()['report'])
done = ship('gate', '--report', str(report), check=False)
gate = json.loads((report / 'gate.json').read_text()) if (report / 'gate.json').exists() else {}
if done.returncode == 0:
    answer(gate_result='train' if gate.get('trainWaiting') else 'passed')
else:
    answer(gate_result='failed')
