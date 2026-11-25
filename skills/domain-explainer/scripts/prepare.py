#!/usr/bin/env python3
"""Chooses the explainer's folder: explainers/<case>/ in this repository (ignored by git), because a step runs from its scripts folder.
The page is shown in Pane with `runpane panels open --file`.

stdin:  {"state": {"case": str, "brief": str}}
stdout: {"folder": str}
"""

import re
import sys
from pathlib import Path

from common import REPO, finish, state

case = state()['case']
if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', case):
    sys.exit(f'domain-explainer: the case {case!r} must be lowercase letters and digits joined by dashes, like sc-4')
folder = REPO / 'explainers' / case
folder.mkdir(parents=True, exist_ok=True)
finish(folder=str(folder))
