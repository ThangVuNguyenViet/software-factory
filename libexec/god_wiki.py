"""GOD's memory as a dated wiki (ticket #562, from mattpocock/skills chief-of-staff "Remember"): index.md plus one page per topic.
History, not the present: every claim carries its date, a claim about code cites the commit it was true at, a change adds a new
dated claim and marks the old one superseded. Layout and the entry line are in god/wiki/README.md.

Entry line:  - [e012] 2026-10-09: claim text {key: topic-key} {src: path} @abc1234 · superseded by e020 · supersedes e003
An undated entry reads `undated:` where the date goes."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from dataclasses import dataclass, field, replace
from datetime import date as _date
from pathlib import Path
from typing import Optional

DATE = re.compile(r'\b(\d{4}-\d{2}-\d{2})\b')
ENTRY = re.compile(r'^- \[(e\d+)\] (\d{4}-\d{2}-\d{2}|undated): (.*)$')
KEY = re.compile(r'\s*\{key: ([^}]+)\}')
SRC = re.compile(r'\s*\{src: ([^}]+)\}')
COMMIT = re.compile(r'\s@([0-9a-f]{7,40})\b')
SUPERSEDED = re.compile(r'\s·\s*superseded by (e\d+)')
SUPERSEDES = re.compile(r'\s·\s*supersedes (e\d+)')
INDEX = 'index.md'


@dataclass(frozen=True)
class Entry:
    id: str
    date: Optional[str]
    text: str                       # the claim, without the markers
    page: str = ''
    key: Optional[str] = None
    src: Optional[str] = None
    commit: Optional[str] = None
    superseded_by: Optional[str] = None
    supersedes: Optional[str] = None

    def line(self) -> str:
        out = f'- [{self.id}] {self.date or "undated"}: {self.text}'
        out += f' {{key: {self.key}}}' if self.key else ''
        out += f' {{src: {self.src}}}' if self.src else ''
        out += f' @{self.commit}' if self.commit else ''
        out += f' · superseded by {self.superseded_by}' if self.superseded_by else ''
        out += f' · supersedes {self.supersedes}' if self.supersedes else ''
        return out


@dataclass(frozen=True)
class Finding:
    kind: str       # undated | superseded | contradiction | orphan | dangling | stale | malformed
    entry: str      # entry id, or the page file name for an orphan
    why: str

    def __str__(self) -> str:
        return f'{self.kind}: {self.entry}: {self.why}'


def parse_entry(line: str, page: str = '') -> Optional[Entry]:
    m = ENTRY.match(line.rstrip())
    if not m:
        return None
    eid, when, rest = m.groups()
    out = {}
    for name, rx in (('superseded_by', SUPERSEDED), ('supersedes', SUPERSEDES), ('commit', COMMIT), ('src', SRC), ('key', KEY)):
        found = rx.search(rest)
        if found:
            out[name] = found.group(1).strip()
            rest = rest[:found.start()] + rest[found.end():]
    return Entry(eid, None if when == 'undated' else when, rest.strip(), page, **out)


def slug(text: str) -> str:
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-') or 'general'


# ---- reading and writing the wiki -------------------------------------------------------------------------------------------

def read_wiki(wiki: Path) -> dict:
    """page name -> entries in file order, for every page except the index."""
    pages = {}
    for file in sorted(Path(wiki).glob('*.md')):
        if file.name in (INDEX, 'README.md'):
            continue
        pages[file.stem] = [e for e in (parse_entry(l, file.stem) for l in file.read_text().splitlines()) if e]
    return pages


def write_page(wiki: Path, name: str, entries: list, title: Optional[str] = None) -> None:
    file = Path(wiki) / f'{name}.md'
    head = title or (file.read_text().splitlines()[0].lstrip('# ') if file.exists() else name.replace('-', ' ').capitalize())
    file.write_text(f'# {head}\n\n' + '\n'.join(e.line() for e in entries) + '\n')


def write_index(wiki: Path) -> None:
    pages = read_wiki(wiki)
    lines = ['# Index', '', 'Read this first. One line per entry; the page holds the full claim. Every claim is dated (README.md).', '']
    for name, entries in pages.items():
        title = (Path(wiki) / f'{name}.md').read_text().splitlines()[0].lstrip('# ')
        lines += [f'## [{title}]({name}.md)', '']
        for e in entries:
            gist = e.text if len(e.text) <= 90 else e.text[:87].rstrip() + '...'
            mark = f' (superseded by {e.superseded_by})' if e.superseded_by else ''
            lines.append(f'- {e.id} {e.date or "undated"}: {gist}{mark}')
        lines.append('')
    (Path(wiki) / INDEX).write_text('\n'.join(lines))


def _next_id(wiki: Path) -> str:
    ids = [int(e.id[1:]) for es in read_wiki(wiki).values() for e in es]
    return f'e{max(ids, default=0) + 1:03d}'


# ---- migration ---------------------------------------------------------------------------------------------------------------

def split_entries(text: str) -> list:
    """(heading, tag, entry text) for each top-level bullet of a flat MEMORY.md; indented lines belong to the bullet above."""
    out, heading, cur = [], None, None
    for raw in text.splitlines():
        if raw.startswith('#'):
            cur = None
            heading = raw.lstrip('# ').strip() if raw.startswith('##') else None
        elif raw.startswith(('- ', '* ')):
            cur = [heading, raw[2:].strip()]
            out.append(cur)
        elif raw.strip() and cur is not None and raw[:1] in ' \t':
            cur[1] += ' ' + raw.strip()
        elif not raw.strip():
            cur = None
        elif cur is not None:
            cur[1] += ' ' + raw.strip()
    return [(h, t) for h, t in out]


def migrate(memory: Path, wiki: Path) -> dict:
    """Split MEMORY.md into dated pages plus an index. Keeps the original as MEMORY.md.pre-wiki (once). Every entry is accounted for:
    the count in must equal the count out, or this raises."""
    memory, wiki = Path(memory), Path(wiki)
    text = memory.read_text()
    backup = memory.with_name(memory.name + '.pre-wiki')
    if not backup.exists():
        shutil.copy2(memory, backup)
    items = split_entries(text)
    pages: dict = {}
    for n, (heading, body) in enumerate(items, 1):
        tag = re.match(r'\[([a-z][a-z -]*)\]\s*', body)
        topic = slug(heading) if heading else slug(tag.group(1)) + 's' if tag and tag.group(1) == 'correction' else slug(tag.group(1)) if tag else 'general'
        found = DATE.search(body)
        # the claim text keeps its words; markers already in the text stay for parse_entry to read
        e = parse_entry(f'- [e{n:03d}] {found.group(1) if found else "undated"}: {body}', topic)
        pages.setdefault(topic, []).append(e)
    wiki.mkdir(parents=True, exist_ok=True)
    for name, entries in pages.items():
        write_page(wiki, name, entries)
    write_index(wiki)
    out = sum(len(v) for v in read_wiki(wiki).values())
    if out != len(items):
        raise RuntimeError(f'migration lost entries: {len(items)} in, {out} out')
    return {'entries': out, 'pages': sorted(pages), 'undated': sum(1 for es in pages.values() for e in es if not e.date),
            'backup': str(backup)}


# ---- ingest ------------------------------------------------------------------------------------------------------------------

def add(wiki: Path, page: str, text: str, date: Optional[str] = None, supersedes: Optional[str] = None) -> Entry:
    """Ingest one claim into a page (created when new) and refresh the index. `text` may carry {key: ..} {src: ..} @commit markers."""
    wiki = Path(wiki)
    wiki.mkdir(parents=True, exist_ok=True)
    e = parse_entry(f'- [{_next_id(wiki)}] {date or _date.today().isoformat()}: {text}', page)
    e = replace(e, supersedes=supersedes)
    entries = read_wiki(wiki).get(page, []) + [e]
    write_page(wiki, page, entries)
    if supersedes:
        supersede(wiki, supersedes, e.id)
    write_index(wiki)
    return e


def supersede(wiki: Path, old: str, new: str) -> None:
    """Mark `old` superseded by `new`, and `new` as superseding `old`. Claims are never deleted."""
    wiki = Path(wiki)
    pages = read_wiki(wiki)
    for name, entries in pages.items():
        changed = False
        for i, e in enumerate(entries):
            if e.id == old and not e.superseded_by:
                entries[i], changed = replace(e, superseded_by=new), True
            elif e.id == new and not e.supersedes:
                entries[i], changed = replace(e, supersedes=old), True
        if changed:
            write_page(wiki, name, entries)
    write_index(wiki)


# ---- lint --------------------------------------------------------------------------------------------------------------------

def _source_date(src: str, repo: Optional[Path]) -> Optional[str]:
    path = Path(src).expanduser()
    if not path.is_absolute() and repo:
        path = Path(repo) / src
    if not path.exists():
        return None
    if repo and (Path(repo) / '.git').exists():
        done = subprocess.run(['git', '-C', str(repo), 'log', '-1', '--format=%cs', '--', str(path)], capture_output=True, text=True, check=False)
        if done.stdout.strip():
            return done.stdout.strip()
    return _date.fromtimestamp(os.path.getmtime(path)).isoformat()


def lint(wiki: Path, repo: Optional[Path] = None) -> list:
    """Findings, in a stable order: undated claim, superseded claim (history kept; archive candidates), two live claims with the same
    {key} (the older one is named: supersede it), an orphan page (not in the index) or index link to a missing page, a supersede
    pointer to nothing or one the other side does not return, a claim dated before its {src} last changed."""
    wiki = Path(wiki)
    pages = read_wiki(wiki)
    every = {e.id: e for es in pages.values() for e in es}
    out = []
    index = (wiki / INDEX).read_text() if (wiki / INDEX).exists() else ''
    for name in pages:
        if f'({name}.md)' not in index:
            out.append(Finding('orphan', f'{name}.md', 'page is not in index.md'))
    for link in re.findall(r'\]\(([^)]+\.md)\)', index):
        if not (wiki / link).exists():
            out.append(Finding('orphan', link, 'index.md links a page that does not exist'))
    for file in sorted(wiki.glob('*.md')):
        if file.name in (INDEX, 'README.md'):
            continue
        for l in file.read_text().splitlines():
            if l.startswith('- ') and not ENTRY.match(l):
                out.append(Finding('malformed', file.name, f'not an entry line: {l[:60]}'))
    for e in every.values():
        if not e.date:
            out.append(Finding('undated', e.id, f'no date on "{e.text[:60]}"'))
        if e.superseded_by:
            new = every.get(e.superseded_by)
            if not new:
                out.append(Finding('dangling', e.id, f'superseded by {e.superseded_by}, which does not exist'))
            else:
                out.append(Finding('superseded', e.id, f'by {new.id}; keep as history'))
                if new.supersedes != e.id:
                    out.append(Finding('dangling', new.id, f'does not say it supersedes {e.id}'))
        if e.supersedes and e.supersedes not in every:
            out.append(Finding('dangling', e.id, f'supersedes {e.supersedes}, which does not exist'))
        if e.src and e.date:
            newer = _source_date(e.src, repo)
            if newer and newer > e.date:
                out.append(Finding('stale', e.id, f'dated {e.date}, but {e.src} changed {newer}'))
    live: dict = {}
    for e in every.values():
        if e.key and not e.superseded_by:
            live.setdefault(e.key, []).append(e)
    for key, es in live.items():
        if len(es) > 1:
            es = sorted(es, key=lambda e: e.date or '')
            for old in es[:-1]:
                out.append(Finding('contradiction', old.id, f'live claims on "{key}": {old.id} is older than {es[-1].id}; supersede it'))
    return out
