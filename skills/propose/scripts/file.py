#!/usr/bin/env python3
"""Files the tickets (bin/sdlc file-tickets): labels, sub-issues of the map, blockers. A re-run files nothing new.

stdin:  {"state": {"tickets": str, "folder": str}}
stdout: {"filed": object}
"""

from common import finish, save, state, tool

current = state()
filed = tool('file-tickets', current['tickets'])
save(current['folder'], 'filed.json', filed)
finish(filed=filed)
