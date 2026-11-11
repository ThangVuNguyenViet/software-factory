#!/usr/bin/env python3
"""Says what the run proposed: the tickets it filed, or why it filed none. Every branch of the procedure ends here.

stdin:  {"state": {"folder": str}}
stdout: {"proposed": list, "outcome": str}
`outcome` is filed, nothing-to-propose (the decision found no signal worth an idea) or dropped (the owner turned the explainer down).
"""

import json
from pathlib import Path

from common import finish, save, state

folder = Path(state()['folder'])
filed = folder / 'filed.json'
if filed.exists():
    tickets = json.loads(filed.read_text())['tickets']
    proposed, outcome = [ticket['url'] for ticket in tickets], 'filed'
else:
    proposed, outcome = [], 'dropped' if (folder / 'explainer.txt').exists() else 'nothing-to-propose'
save(folder, 'result.json', {'proposed': proposed, 'outcome': outcome})
finish(proposed=proposed, outcome=outcome)
