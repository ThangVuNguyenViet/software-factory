#!/usr/bin/env python3
"""Screenshots each candidate page into the topic's shots/ folder, with headless Chrome under any harness.

stdin:  {"state": {"folder": str, "candidates": [{"name": str, "url": str}]}}
stdout: {"captured": [{"name", "url", "screenshot", "error"?}]}

Headless Chrome captures each page at 1440x900: UI_RESEARCH_CHROME, else the macOS Google Chrome, else chromium or google-chrome on
PATH. Nothing here needs an agent harness. In an AO session (AO_SESSION_ID set) the session's browser is an adapter tried when Chrome
cannot capture: `ao browser open <url>` then `ao browser screenshot <path>` (AO overrides the binary). A page nothing can capture is
listed with its error, so the agent replaces it.
"""

import os
import shutil
import subprocess
from pathlib import Path

from common import finish, slug, state

MAC_CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'
AO = os.environ.get('AO', 'ao')


def chrome_binary():
    if os.environ.get('UI_RESEARCH_CHROME'):
        return os.environ['UI_RESEARCH_CHROME']
    if Path(MAC_CHROME).exists():
        return MAC_CHROME
    return next(filter(None, map(shutil.which, ('chromium', 'chromium-browser', 'google-chrome', 'google-chrome-stable'))), MAC_CHROME)


def captured(path):
    return path.exists() and path.stat().st_size > 0


def chrome(url, path):
    binary = chrome_binary()
    if not Path(binary).exists():
        return f'no headless Chrome at {binary} (set UI_RESEARCH_CHROME)'
    run = subprocess.run(
        [binary, '--headless=new', '--disable-gpu', '--no-first-run', '--hide-scrollbars', '--window-size=1440,900',
         '--virtual-time-budget=10000', f'--screenshot={path}', url],
        capture_output=True, text=True, timeout=90, check=False,
    )  # fmt: skip
    return None if captured(path) else (run.stderr.strip()[-200:] or 'headless Chrome wrote nothing')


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
    if not captured(path):
        entry['error'] = '; '.join(errors)
    results.append(entry)
finish(captured=results)
