"""Anything the person reads is HTML, never raw Markdown (owner, 2026-11-26: "the page was rendered raw. I can't read anything at
all. fix this, and also make sure this never happen again").

Every card path (cards.ask, cards.relay, and review_card.post through them) and every page software-factory opens for the person
(page_opened.open_page) passes its files through here before Pane sees them:

    page(path)        -> the path the person is shown: an .html or any other file as it is; a .md, .markdown or .txt is rendered
                         to <name>.html beside it. Raises Unreadable when it cannot render: the card is not posted and nothing
                         opens, never the raw file instead.
    links(items)      -> notify --links entries, each Markdown or text path (or file: url) replaced by its page.
    card_args(args)   -> notify args with their --links rendered.

The renderer is this repository's review/markdown-page.mjs (`node review/markdown-page.mjs --in NOTE.md --out PAGE.html`: the
review-page theme, each Mermaid fence drawn by archify when it is installed (`--archify`, pane/archify_graph.py), pictures copied beside
the page), the same page builder hackathon's
scripts/ship/markdown-page.mjs ports; Python calls it with node, which every step that posts a card already needs for its
review page. SF_MARKDOWN_PAGE names another renderer script (the tests). Parses on Python 3.9.
"""

import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify_graph  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
RENDERER = ROOT / 'review' / 'markdown-page.mjs'
RAW = ('.md', '.markdown', '.txt')


class Unreadable(Exception):
    """A file the person would read raw, and it could not be rendered to HTML."""


def is_raw(path):
    return Path(urlparse(str(path)).path if str(path).startswith('file:') else str(path)).suffix.lower() in RAW


def html_path(path):
    """Where the page of a Markdown or text file is written: note.md -> note.html, log.txt -> log.txt.html."""
    path = Path(str(path))
    return path.with_name(path.name + '.html') if path.suffix.lower() == '.txt' else path.with_suffix('.html')


def renderer():
    return os.environ.get('SF_MARKDOWN_PAGE') or str(RENDERER)


def page(path):
    """The page the person is shown for `path`: itself unless it is Markdown or text, which is rendered to HTML beside it."""
    path = Path(str(path))
    if not is_raw(path):
        return path
    if not path.is_file():
        raise Unreadable(f'{path} does not exist, so it cannot be rendered to HTML for the person')
    text = path.suffix.lower() == '.txt'
    out = html_path(path)
    source = path
    if text:
        # plain text reads as written: one fenced block in a Markdown note beside it
        source = path.with_name(path.name + '.md')
        source.write_text('```\n' + path.read_text(errors='replace').replace('```', "'''") + '\n```\n')
    try:
        done = subprocess.run(
            ['node', renderer(), '--in', str(source), '--out', str(out), '--title', path.stem, *(['--archify'] if archify_graph.find() else [])],
            capture_output=True, text=True, check=False, timeout=120,
        )  # fmt: skip
    except (OSError, subprocess.TimeoutExpired) as why:
        raise Unreadable(f'{path} could not be rendered to HTML: {why}') from None
    written = out.is_file() and out.stat().st_mtime >= path.stat().st_mtime
    if done.returncode != 0 or not written or '<html' not in out.read_text(errors='replace')[:4000].lower():
        said = (done.stderr or done.stdout or '').strip()[-400:]
        raise Unreadable(f'{path} could not be rendered to HTML (exit {done.returncode}): {said or "no page written"}')
    return out


def links(items):
    """Notify --links entries with every Markdown or text path (or file: url) replaced by its rendered page."""
    shown = []
    for item in items or []:
        if not isinstance(item, dict):
            shown.append(item)
            continue
        item = dict(item)
        for key in ('path', 'file'):
            if item.get(key) and is_raw(item[key]):
                was = Path(str(item[key])).name
                item[key] = str(page(item[key]))
                if (item.get('label') or was) == was:
                    item['label'] = Path(item[key]).name
        url = str(item.get('url') or '')
        if url.startswith('file:') and is_raw(url):
            item['url'] = page(unquote(urlparse(url).path)).as_uri()
        shown.append(item)
    return shown


def card_args(args):
    """Notify args with --links rendered (a copy; the caller's list is unchanged)."""
    args = list(args)
    for k, value in enumerate(args[:-1]):
        if value == '--links':
            try:
                items = json.loads(args[k + 1])
            except ValueError:
                continue
            args[k + 1] = json.dumps(links(items))
    return args
