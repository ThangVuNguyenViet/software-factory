#!/usr/bin/env python3
"""Renders the page from the checked JSON (explainer/render-explainer.mjs), into the JSON's own folder.

stdin:  {"state": {"checked": str}}
stdout: {"page": str}
"""
import json
import sys
from pathlib import Path

from common import finish, node, state

source = Path(state()['checked'])
result = node('render-explainer.mjs', str(source), '--out', str(source.parent))
if result.returncode:
    sys.exit(f'domain-explainer: rendering failed: {result.stderr.strip()}')
finish(page=json.loads(result.stdout)['page'])
