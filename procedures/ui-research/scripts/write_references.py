#!/usr/bin/env python3
"""Writes references.json from the studied references and checks it with the worker gate's own check.

stdin:  {"state": {"folder": str, "topic": str, "walkthrough_file": str,
                   "studied": [{"name", "url", "screenshot", "takeaway", "avoid"}], "minimum": int}}
stdout: {"written": str, "complete": int}
A reference is a screen someone used: its screenshot must be a step of a flow walked in walkthrough.json for that product, past its sign-in
(not a `gate` step), never a marketing page or a login. A file the gate would refuse fails this step too, with the gate's reasons.
"""

import json
import sys
from pathlib import Path

from common import check, finish, state

current = state()
walkthrough = json.loads(Path(current['walkthrough_file']).read_text())
used = {
    (walk['name'], step['screenshot'])
    for walk in walkthrough['products']
    for flow in walk['flows']
    if flow['status'] == 'done'
    for step in flow.get('steps') or []
    if not step.get('gate')
}
untried = [
    f'{ref.get("name")}: {ref.get("screenshot")} is not a screen walked past the sign-in in walkthrough.json; a reference is a screen of '
    'the product in use, not a page or a login'
    for ref in current['studied']
    if (ref.get('name'), ref.get('screenshot')) not in used
]
if untried:
    sys.exit('ui-research: references come from trying the product:\n' + '\n'.join(untried))
path = Path(current['folder']) / 'references.json'
references = [{key: ref.get(key, '') for key in ('name', 'url', 'screenshot', 'takeaway', 'avoid')} for ref in current['studied']]
path.write_text(json.dumps({'topic': current['topic'], 'references': references}, indent=1, ensure_ascii=False) + '\n')
result = check(path, current.get('minimum') or 3)
if result['problems']:
    sys.exit('ui-research: the worker gate would refuse this references.json:\n' + '\n'.join(result['problems']))
finish(written=str(path), complete=result['complete'])
