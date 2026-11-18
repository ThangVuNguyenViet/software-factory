#!/usr/bin/env python3
"""Saves the owner's grill answers in the effort's assets (bin/sdlc grill-log), so find-prior-research finds them and nobody asks again.

stdin:  {"state": {"effort": str, "idea": str, "answers": list}}
stdout: {"grill_log": str}
"""

import json

from common import finish, state, tool

current = state()
result = tool('grill-log', 'append', current['effort'], '--round', '-', '--idea', current['idea'], '--root', '.', stdin=json.dumps(current['answers']))
finish(grill_log=result['log'])
