#!/usr/bin/env python3
"""Screenshots each candidate page into the topic's shots/ folder, with headless Chrome under any harness.

stdin:  {"state": {"folder": str, "candidates": [{"name": str, "url": str}]}}
stdout: {"captured": [{"name", "url", "screenshot", "phone"?, "fit"?, "error"?}]}

Headless Chrome captures each page at 1440x900, then at phone width (390x844, an iPhone user agent) into shots/<name>-phone.png; a
page with no phone shot keeps its desktop one, and the owner's page says the phone view is missing. A candidate's `fit` passes through.
The desktop capture: UI_RESEARCH_CHROME, else the macOS Google Chrome, else chromium or google-chrome on
PATH. Nothing here needs an agent harness. A page Chrome cannot capture is
listed with its error, so the agent replaces it.
"""

import subprocess
from pathlib import Path

from common import captured, chrome, finish, slug, state

current = state()
folder = Path(current['folder'])
captures = [chrome]
results = []
for candidate in current['candidates']:
    path = folder / 'shots' / f'{slug(candidate["name"])}.png'
    errors = []
    for capture in captures:
        try:
            error = capture(candidate['url'], path)
        except (OSError, subprocess.TimeoutExpired) as failure:
            error = str(failure)
        if error is None:
            break
        errors.append(error)
    entry = {'name': candidate['name'], 'url': candidate['url'], 'screenshot': f'shots/{path.name}'}
    if 'fit' in candidate:
        entry['fit'] = candidate['fit']
    if not captured(path):
        entry['error'] = '; '.join(errors)
    else:
        phone_shot = path.with_name(f'{path.stem}-phone.png')
        try:
            chrome(candidate['url'], phone_shot, phone=True)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if captured(phone_shot):
            entry['phone'] = f'shots/{phone_shot.name}'

    results.append(entry)
finish(captured=results)
