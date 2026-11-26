"""A review or build run's page is opened, and code can prove it (owner, 2026-11-26, after baron #96-#98 merged with no page seen).

Every step that ends a review or build opens its page with `open_page`, which runs `runpane panels open --file <page> --json` and
writes the result to `$PANE_SCRATCH_DIR/page-opened.json`: the page, its sha256, the panel id, the file path Pane opened and the
whole JSON answer. A step later in the run (the decision, the merge) calls `check` and refuses when the record is missing, names
another page, has no panel id, or the page changed after it was opened. A step that is refused ends the run failed with `fail_run`
(a `runpane report --state failed` with the note), so nothing reaches the person's decision without its page.

`runpane` is the step's own caller: runpane(*args) -> (json, completed process), with --json added.
"""

import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import readable  # noqa: E402

RECORD = 'page-opened.json'


class NotOpened(Exception):
    """The page was not opened, or no record proves it was."""


def digest(page):
    return hashlib.sha256(Path(page).read_bytes()).hexdigest()


def open_page(runpane, page, scratch, title=None, as_url=False):
    """Opens `page` beside the run with `panels open --file` and records Pane's answer; raises NotOpened when Pane did not open it.
    Only HTML opens: a .md, .markdown or .txt is rendered to its page first, and a render that fails opens nothing.
    With `as_url` it opens `--url file://<page>`, a browser panel where the page's scripts run (--file opens an editor panel)."""
    page = Path(page).absolute()
    if not page.is_file():
        raise NotOpened(f'no page at {page}')
    try:
        page = readable.page(page).absolute()  # only HTML opens for the person: a .md is rendered first (pane/readable.py)
    except readable.Unreadable as why:
        raise NotOpened(str(why)) from None
    where = ['--url', page.as_uri()] if as_url else ['--file', str(page)]
    args = ['panels', 'open', *where, '--source', 'agent', '--yes']
    args += ['--title', title] if title else []
    result, done = runpane(*args)
    if done.returncode != 0 or result.get('ok') is False or not result.get('panelId'):
        said = (done.stderr or done.stdout or '').strip()[-400:]
        raise NotOpened(f'Pane did not open {page} (exit {done.returncode}): {said or json.dumps(result)[:400]}')
    record = {
        'page': str(page),
        'sha256': digest(page),
        'panelId': result['panelId'],
        'paneId': result.get('paneId'),
        'filePath': result.get('filePath'),
        'result': result,
        'at': time.strftime('%Y-%m-%dT%H:%M:%S%z'),
    }
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    (scratch / RECORD).write_text(json.dumps(record, indent=1))
    return record


def check(scratch, page):
    """The record that `page` was opened, or NotOpened saying what is missing."""
    path = Path(scratch) / RECORD
    if not path.is_file():
        raise NotOpened(f'no {path}: the page was never opened with runpane panels open --file')
    try:
        record = json.loads(path.read_text())
    except ValueError as bad:
        raise NotOpened(f'{path} is not JSON: {bad}') from None
    page = Path(page).absolute()
    if readable.is_raw(page):
        page = readable.html_path(page)
    if record.get('page') != str(page):
        raise NotOpened(f"{path} records {record.get('page')}, not this run's page {page}")
    if not record.get('panelId'):
        raise NotOpened(f'{path} has no panel id: Pane never answered with the panel it opened')
    if not page.is_file():
        raise NotOpened(f'the page {page} is gone')
    if digest(page) != record.get('sha256'):
        raise NotOpened(f'{page} changed after it was opened in panel {record["panelId"]}')
    return record


def fail_run(runpane, note, pr=None, head=None):
    """Ends the run failed in the orchestrator's eyes: a `report --state failed` carrying the note. Returns True when Pane took it."""
    args = ['report', '--state', 'failed', '--summary', note]
    args += ['--pr', str(pr)] if pr else []
    args += ['--head', head] if head else []
    _, done = runpane(*args)
    return done.returncode == 0
