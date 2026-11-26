"""What a ticket is built on, read by code (owner, 2026-11-26): its BASE, the published artifact it must match, and the gate a
review passes before the PR's page. No model decides any of it.

    parse(text)                      -> {'base': [entries], 'references': [entries], 'rewrite_reason': str, 'none': str}
    resolve(repo, entries, home)     -> (entries with 'where' set, problems): in the repository, outside it (to copy), or missing
    copy_in(repo, entry, store)      -> the repository path an outside Base was copied to
    measure(repo, since, paths)      -> {'base_lines', 'deleted', 'kept', 'new', 'share'}: how much of the Base the branch keeps
    drift(path)                      -> (items, problem): the UI reviewer's drift list, $PANE_SCRATCH_DIR/drift.json
    verdict(...)                     -> problems that block the ready step, [] when the review passes

A ticket names its Base on a `Base:` line: existing code (a file or folder in the repository) or a published artifact (a URL or an
image), several separated by commas; `Base: none (new: <why>)` says there is nothing to build on, and why. A reference to match side by side is a URL or an image on the `Base:` or a `Reference:` line,
a claude.ai artifact link anywhere in the ticket, or an image path anywhere in it. A GitHub issue or PR link is never a reference.

The Base outside the repository rule (deterministic): a path that exists on this Mac, is not inside the repository and is at most
COPY_LIMIT bytes is copied into the repository (ship.json `base.store`, default docs/base) and committed on the branch, and the
copy is the Base from then on; anything else (missing, too big, unreadable) blocks the run with the reason.

Reuse: the share of the Base's source lines (SOURCE suffixes) the branch deletes or replaces since the commit the Base was read
at. Over ship.json `reuse.maxRewrite` (default MAX_REWRITE) the review fails unless the ticket or the PR has a `Rewrite reason:`
line. The module parses on Python 3.9.
"""

import json
import re
import shutil
import subprocess
from pathlib import Path

MAX_REWRITE = 0.5
DEFAULT_STORE = 'docs/base'
COPY_LIMIT = 20_000_000  # bytes; a larger Base outside the repository blocks instead of bloating it
SKIP_DIRS = {'.git', 'node_modules', 'dist', 'build', '.astro', '.next', '.dart_tool', '__pycache__'}
SOURCE = {
    '.astro', '.c', '.cjs', '.css', '.dart', '.go', '.h', '.htm', '.html', '.java', '.js', '.jsx', '.kt', '.less', '.mjs', '.py',
    '.rb', '.rs', '.sass', '.scss', '.sh', '.svelte', '.svg', '.swift', '.ts', '.tsx', '.vue',
}  # fmt: skip
IMAGE = ('.png', '.jpg', '.jpeg', '.webp', '.gif')
WIDTHS = (1440, 390)

BASE_LINE = re.compile(r'^[ \t>*_-]*\**base\**[ \t]*:\**[ \t]*(.*)$', re.IGNORECASE | re.MULTILINE)
REFERENCE_LINE = re.compile(r'^[ \t>*_-]*\**reference\**[ \t]*:\**[ \t]*(.*)$', re.IGNORECASE | re.MULTILINE)
REASON_LINE = re.compile(r'^[ \t>*_-]*\**rewrite reason\**[ \t]*:\**[ \t]*(.*\S)[ \t]*$', re.IGNORECASE | re.MULTILINE)
ARTIFACT = re.compile(r'https?://(?:claude\.ai/(?:public/)?artifacts|claude\.site/artifacts)/[\w./?=&%-]+', re.IGNORECASE)
URL = re.compile(r'https?://[^\s)>\]`"\']+')
IMAGE_PATH = re.compile(r'(?<![\w/.:-])((?:~/|/|\./)?[\w.@-]+(?:/[\w.@ -]*[\w.@-])*\.(?:png|jpe?g|webp|gif))\b', re.IGNORECASE)
GITHUB = re.compile(r'https?://github\.com/[^/]+/[^/]+/(?:issues|pull)/\d+')
BASE_NONE = re.compile(r'^\s*`?none`?\s*\((?:new:\s*)?(?P<why>[^)]*\S)[^)]*\)', re.IGNORECASE)
NONE_WORD = re.compile(r'^(?:none|n/?a|-|nothing)\.?$', re.IGNORECASE)


def kind_of(value):
    if URL.fullmatch(value):
        return 'url'
    return 'image' if value.lower().endswith(IMAGE) else 'path'


def values(line):
    """The values of one `Base:` line: markdown links and backticks unwrapped, split on commas and ` and `."""
    line = re.sub(r'\[[^\]]*\]\(([^)]+)\)', r'\1', line)
    line = line.replace('`', '')
    found = []
    for part in re.split(r',|\s+and\s+|;', line):
        part = part.strip().strip('*_').rstrip('.').strip()
        part = re.split(r'\s+\(', part)[0].strip()
        if part and not NONE_WORD.match(part) and ' ' not in part.strip():
            found.append(part)
    return found


def entry(value):
    return {'value': value, 'kind': kind_of(value)}


def parse(text):
    text = text or ''
    base = [entry(v) for line in BASE_LINE.findall(text) for v in values(line)]
    seen, references = set(), []

    def add(value):
        if value not in seen and not GITHUB.match(value):
            seen.add(value)
            references.append(entry(value))

    for item in base:
        if item['kind'] in ('url', 'image'):
            add(item['value'])
    for line in REFERENCE_LINE.findall(text):
        for value in values(line):
            if kind_of(value) in ('url', 'image'):
                add(value)
    for found in ARTIFACT.findall(text):
        add(found.rstrip('.'))
    for found in IMAGE_PATH.findall(URL.sub(' ', text)):
        add(found)
    reasons = REASON_LINE.findall(text)
    nothing = [found.group('why') for line in BASE_LINE.findall(text) for found in [BASE_NONE.match(line)] if found]
    return {'base': base, 'references': references, 'rewrite_reason': reasons[-1] if reasons else '', 'none': nothing[0] if nothing else ''}


def resolve(repo, entries, home=None):
    """Each path entry gets `where`: `repo` (with its repository path), `outside` (an absolute path to copy) or `missing`. A URL is
    `published`. Returns (entries, problems)."""
    repo = Path(repo).resolve()
    home = Path(home or Path.home())
    out, problems = [], []
    for item in entries:
        item = dict(item)
        if item['kind'] == 'url':
            item['where'] = 'published'
            out.append(item)
            continue
        raw = item['value']
        path = home / raw[2:] if raw.startswith('~/') else Path(raw)
        path = path if path.is_absolute() else repo / path
        try:
            inside = path.resolve().relative_to(repo)
        except ValueError:
            inside = None
        if inside is not None and path.exists():
            item.update(where='repo', path=str(inside))
        elif inside is None and path.exists():
            item.update(where='outside', source=str(path))
        else:
            item['where'] = 'missing'
            problems.append(f'{raw} cannot be read from the worktree ({path})')
        out.append(item)
    return out, problems


def size_of(path):
    path = Path(path)
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob('*') if p.is_file() and not (set(p.parts) & SKIP_DIRS))


def store(repo):
    try:
        found = json.loads((Path(repo) / 'ship.json').read_text()).get('base', {}).get('store')
    except (OSError, ValueError, AttributeError):
        found = None
    return (found or DEFAULT_STORE).rstrip('/')


def copy_in(repo, item, where=None):
    """Copies an outside Base into the repository; returns its repository path. Raises ValueError when it may not be copied."""
    source = Path(item['source'])
    size = size_of(source)
    if size > COPY_LIMIT:
        raise ValueError(f'{item["value"]} is {size // 1_000_000} MB, over the {COPY_LIMIT // 1_000_000} MB a Base copy may be')
    rel = f'{where or store(repo)}/{source.name}'
    dest = Path(repo) / rel
    if dest.exists():
        shutil.rmtree(dest) if dest.is_dir() else dest.unlink()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        shutil.copytree(source, dest, ignore=shutil.ignore_patterns(*SKIP_DIRS))
    else:
        shutil.copy2(source, dest)
    return rel


def git(repo, *args):
    done = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, text=True, check=False)
    return done.stdout if done.returncode == 0 else ''


def source_lines(repo, since, paths):
    """{file: lines} of the Base's source files at `since`."""
    found = {}
    listed = git(repo, 'ls-tree', '-r', '--name-only', since, '--', *paths).split('\n') if paths else []
    for name in filter(None, listed):
        if Path(name).suffix.lower() in SOURCE:
            found[name] = git(repo, 'show', f'{since}:{name}').count('\n')
    return found


def numstat(repo, since, *paths):
    """(additions, deletions) per file of the branch since `since`, the working tree included."""
    out = {}
    for line in git(repo, 'diff', '--numstat', since, '--', *paths).splitlines():
        parts = line.split('\t')
        if len(parts) == 3 and parts[0] != '-':
            out[parts[2]] = (int(parts[0]), int(parts[1]))
    return out


def measure(repo, since, paths):
    """How much of the Base the branch keeps: its source lines at `since`, the ones the branch deletes or replaces, the new lines in
    the whole change, and `share`, the part of the Base deleted or replaced (0 to 1)."""
    lines = source_lines(repo, since, paths)
    changed = numstat(repo, since, *lines) if lines else {}
    deleted = sum(min(changed.get(name, (0, 0))[1], count) for name, count in lines.items())
    total = sum(lines.values())
    new = sum(adds for adds, _ in numstat(repo, since).values())
    return {
        'base_lines': total, 'deleted': deleted, 'kept': total - deleted, 'new': new, 'files': len(lines),
        'share': round(deleted / total, 4) if total else 0.0,
    }  # fmt: skip


def max_rewrite(repo):
    try:
        found = json.loads((Path(repo) / 'ship.json').read_text()).get('reuse', {}).get('maxRewrite')
    except (OSError, ValueError, AttributeError):
        found = None
    return float(found) if isinstance(found, (int, float)) and 0 <= found <= 1 else MAX_REWRITE


DRIFT_STATUS = ('open', 'fixed')


def drift(path):
    """(items, problem) of the UI reviewer's $PANE_SCRATCH_DIR/drift.json: {"items": [{"where", "what", "width", "status"}]}, status
    open or fixed. A missing or malformed file is a problem, never a pass."""
    path = Path(path)
    if not path.is_file():
        return [], f'the UI reviewer wrote no {path.name}: a ticket with a reference gets a drift list, even an empty one'
    try:
        data = json.loads(path.read_text())
    except ValueError as why:
        return [], f'{path.name} is not JSON: {why}'
    items = data.get('items') if isinstance(data, dict) else None
    if not isinstance(items, list):
        return [], f'{path.name} has no "items" list'
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict) or not str(item.get('what') or '').strip():
            return [], f'{path.name} item {number} has no "what"'
        if item.get('status', 'open') not in DRIFT_STATUS:
            return [], f'{path.name} item {number} has status {item.get("status")!r}; use open or fixed'
    return [dict(item, status=item.get('status', 'open')) for item in items], ''


def open_items(items):
    return [item for item in items if item.get('status', 'open') == 'open']


def reference_shots(folder):
    """{name: path} of the reference images code captured into folder/reference."""
    shots = Path(folder) / 'reference'
    return {p.stem: p for p in sorted(shots.glob('*.png'))} if shots.is_dir() else {}


def verdict(base, scratch, reuse=None, limit=MAX_REWRITE, reason='', ui=True):
    """What blocks the ready step: a reference without the built screens beside it or with open drift, and a rewrite of the Base
    over `limit` with no `Rewrite reason:` line. The reference counts on a UI change only (`ui`, matt-ticket kind). [] when the
    review passes."""
    scratch = Path(scratch)
    problems = []
    if ui and base.get('references'):
        built = scratch / 'built'
        for name in reference_shots(scratch):
            if not (built / f'{name}.png').is_file():
                problems.append(f'no built screen beside the reference {name}: capture it as built/{name}.png')
        if not reference_shots(scratch):
            problems.append('the reference was never captured: run the reference step')
        items, problem = drift(scratch / 'drift.json')
        if problem:
            problems.append(problem)
        problems += [f'drift: {i.get("where") or "screen"}' + (f' at {i["width"]}' if i.get('width') else '') + f': {i["what"]}'
                     for i in open_items(items)]  # fmt: skip
    if reuse and reuse.get('base_lines') and reuse['share'] > limit and not reason:
        problems.append(
            f"the change deletes or replaces {reuse['deleted']} of the Base's {reuse['base_lines']} lines ({reuse['share']:.0%}, over "
            f'{limit:.0%}): build on the Base, or state why on a "Rewrite reason:" line in the PR or the ticket'
        )
    return problems
