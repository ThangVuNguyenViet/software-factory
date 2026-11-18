#!/usr/bin/env python3
"""Opens the run's folder and reads the effort's map in one call (bin/sdlc wayfinder-frontier).

stdin:  {"state": {"signal": str, "map": str}}
stdout: {"folder": str, "frontier": object}
The folder is runs/propose/<time>-<pid>/ under SKILL_RUN_HOME, default software-factory (runs/ is ignored by git); every later step
writes its file there. With no map, the frontier is {"map": null, "frontier": []} and the idea must come from the signal alone.
"""

import os
import time
from pathlib import Path

from common import REPO, finish, save, state, tool

current = state()
folder = Path(os.environ.get('SKILL_RUN_HOME', REPO)) / 'runs' / 'propose' / f'{time.strftime("%Y%m%d-%H%M%S")}-{os.getpid()}'
folder.mkdir(parents=True, exist_ok=True)
save(folder, 'signal.json', {'signal': current['signal'], 'map': current['map']})
frontier = tool('wayfinder-frontier', current['map']) if current['map'].strip() else {'map': None, 'frontier': []}
save(folder, 'frontier.json', frontier)
finish(folder=str(folder), frontier=frontier)
