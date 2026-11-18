#!/usr/bin/env python3
"""Screenshots each candidate page into the topic's shots/ folder, with headless Chrome under any harness.

stdin:  {"state": {"folder": str, "candidates": [{"name": str, "url": str}]}}
stdout: {"captured": [{"name", "url", "screenshot", "phone"?, "fit"?, "error"?}]}

Headless Chrome captures each page at 1440x900, then at phone width (390x844, an iPhone user agent) into shots/<name>-phone.png; a
page with no phone shot keeps its desktop one, and the owner's page says the phone view is missing. A candidate's `fit` passes through.
The desktop capture: UI_RESEARCH_CHROME, else the macOS Google Chrome, else chromium or google-chrome on
PATH. Nothing here needs an agent harness. In an AO session (AO_SESSION_ID set) the session's browser is an adapter tried when Chrome
cannot capture: `ao browser open <url>` then `ao browser screenshot <path>` (AO overrides the binary). A page nothing can capture is
listed with its error, so the agent replaces it.
"""

import os
import subprocess
from pathlib import Path

from common import captured, chrome, finish, slug, state

AO = os.environ.get('AO', 'ao')


def ao_browser(url, path):
    """The AO adapter: the session's own browser, only inside an AO session."""
    opened = subprocess.run([AO, 'browser', 'open', url], capture_output=True, text=True, timeout=60, check=False)
    if opened.returncode:
        return opened.stderr.strip() or 'ao browser open failed'
    shot = subprocess.run([AO, 'browser', 'screenshot', str(path)], capture_output=True, text=True, timeout=60, check=False)
    return None if shot.returncode == 0 and captured(path) else (shot.stderr.strip() or 'ao browser screenshot wrote nothing')


current = state()
folder = Path(current['folder'])
captures = [chrome] + ([ao_browser] if os.environ.get('AO_SESSION_ID') else [])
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
