#!/usr/bin/env python3
"""Chooses the explainer's folder: in an AO session, explainers/<case>/ in the session's artifact folder
($AO_DATA_DIR/artifacts/$AO_SESSION_ID), so the page can be published with `ao artifact add`; else explainers/<case>/ in this repository
(ignored by git), because a step runs from its scripts folder.

stdin:  {"state": {"case": str, "brief": str}}
stdout: {"folder": str}
"""

import os
import re
import sys
from pathlib import Path

from common import REPO, finish, state

case = state()['case']
if not re.fullmatch(r'[a-z0-9]+(-[a-z0-9]+)*', case):
    sys.exit(f'domain-explainer: the case {case!r} must be lowercase letters and digits joined by dashes, like sc-4')
session = os.environ.get('AO_SESSION_ID')
data = Path(os.environ.get('AO_DATA_DIR') or Path.home() / '.ao/data')
folder = (data / 'artifacts' / session if session else REPO) / 'explainers' / case
folder.mkdir(parents=True, exist_ok=True)
finish(folder=str(folder))
