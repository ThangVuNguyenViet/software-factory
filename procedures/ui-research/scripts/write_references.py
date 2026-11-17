#!/usr/bin/env python3
"""Writes references.json from the studied references and checks it with the worker gate's own check.

stdin:  {"state": {"folder": str, "topic": str, "studied": [{"name", "url", "screenshot", "phone"?, "fit"?, "takeaway", "avoid"}],
         "minimum": int}}
stdout: {"written": str, "complete": int}
A file the gate would refuse fails this step, with the gate's reasons.
"""

import json
import sys
from pathlib import Path

from common import check, finish, state

current = state()
path = Path(current['folder']) / 'references.json'
references = [
    {key: ref.get(key, '') for key in ('name', 'url', 'screenshot', 'takeaway', 'avoid')}
    | {key: ref[key] for key in ('phone', 'fit') if ref.get(key) not in (None, '')}
    for ref in current['studied']
]
path.write_text(json.dumps({'topic': current['topic'], 'references': references}, indent=1, ensure_ascii=False) + '\n')
result = check(path, current.get('minimum') or 3)
if result['problems']:
    sys.exit('ui-research: the worker gate would refuse this references.json:\n' + '\n'.join(result['problems']))
finish(written=str(path), complete=result['complete'])
