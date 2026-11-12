#!/usr/bin/env python3
"""Screenshots each candidate page with `ao browser screenshot`, into the topic's shots/ folder.

stdin:  {"state": {"folder": str, "candidates": [{"name": str, "url": str}]}}
stdout: {"captured": [{"name", "url", "screenshot", "error"?}]}

Each page is opened in the session's browser (`ao browser open <url>`) and captured with `ao browser screenshot <path>`. When the
browser cannot capture (no desktop app, a page that does not paint), headless Chrome takes it instead (UI_RESEARCH_CHROME, default
the macOS Google Chrome), at 1440x900. A page neither can capture is listed with its error, so the agent replaces it.
"""

import os
import subprocess
from pathlib import Path

from common import finish, slug, state

CHROME = os.environ.get('UI_RESEARCH_CHROME', '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome')
AO = os.environ.get('AO', 'ao')


def captured(path):
    return path.exists() and path.stat().st_size > 0


def browser(url, path):
    opened = subprocess.run([AO, 'browser', 'open', url], capture_output=True, text=True, timeout=60, check=False)
    if opened.returncode:
        return opened.stderr.strip() or 'ao browser open failed'
    shot = subprocess.run([AO, 'browser', 'screenshot', str(path)], capture_output=True, text=True, timeout=60, check=False)
    return None if shot.returncode == 0 and captured(path) else (shot.stderr.strip() or 'ao browser screenshot wrote nothing')


def chrome(url, path):
    if not Path(CHROME).exists():
        return f'no headless Chrome at {CHROME}'
    run = subprocess.run(
        [CHROME, '--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars', '--window-size=1440,900',
         '--virtual-time-budget=10000', f'--screenshot={path}', url],
        capture_output=True, text=True, timeout=90, check=False,
    )  # fmt: skip
    return None if captured(path) else (run.stderr.strip()[-200:] or 'headless Chrome wrote nothing')


current = state()
folder = Path(current['folder'])
results = []
for candidate in current['candidates']:
    path = folder / 'shots' / f'{slug(candidate["name"])}.png'
    errors = []
    for capture in (browser, chrome):
        try:
            error = capture(candidate['url'], path)
        except (OSError, subprocess.TimeoutExpired) as failure:
            error = str(failure)
        if error is None:
            break
        errors.append(error)
    entry = {'name': candidate['name'], 'url': candidate['url'], 'screenshot': f'shots/{path.name}'}
    if not captured(path):
        entry['error'] = '; '.join(errors)
    results.append(entry)
finish(captured=results)
