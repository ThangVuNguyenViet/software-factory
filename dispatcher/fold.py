"""Related fixes are one task (owner, 5 Dec 2026). A new issue that names files an open task in the same repo is already changing is folded
into that task: one thread, one PR, no parallel PRs on the same files. Decided by code from the issues and PRs, never by whoever filed it
(GOD files with plain `gh issue create`; a rule only in its SOUL would be one more thing to remember). The owner opts an issue out with the
`separate` label."""

import re
import subprocess
from pathlib import Path
from typing import Callable, Iterable, Optional, Set, Tuple

MAX_FOLDS = 2       # a task takes at most two folded issues; past that a new issue is its own task, so no task grows without end
FOLD_MARK = 'Folded in from #'

# steps where the open task can still take more scope; at verify or the merge gate the new work waits for its own task instead
OPEN_STEPS = ('grill', 'prototype', 'prototype-gate', 'build')
EXT = r'(?:py|mjs|cjs|js|ts|tsx|jsx|vue|svelte|astro|dart|css|scss|html|md|ya?ml|json|sh|ps1|sql|go|rs|toml|glsl)'
PATH = re.compile(r'(?<![\w./:-])((?:[\w@.-]+/)+[\w@.-]+|[\w@-]+\.' + EXT + r')(?![\w/])')
GENERIC = {'readme.md', 'package.json', 'index.ts', 'index.js', 'index.html', 'index.mjs', 'main.dart', 'main.py', '__init__.py',
           'agents.md', 'claude.md', 'pubspec.yaml', 'tsconfig.json', 'pnpm-lock.yaml'}


def paths(text: str) -> Set[str]:
    """The files and folders a text names. URLs are dropped; a trailing dot or colon is not part of a path."""
    text = re.sub(r'https?://\S+', ' ', text or '')
    found = set()
    for m in PATH.finditer(text):
        p = m.group(1).strip('.:,;)').lstrip('./')
        if p and not p.startswith('~') and ('/' in p or re.search(r'\.' + EXT + r'$', p)):
            found.add(p.rstrip('/'))
    return found


def _keys(ps: Iterable[str]) -> Set[str]:
    keys = set()
    for p in ps:
        keys.add(p.lower())
        base = p.rsplit('/', 1)[-1].lower()
        if re.search(r'\.' + EXT + r'$', base) and base not in GENERIC:
            keys.add('file:' + base)            # "workers.py" and "dispatcher/workers.py" are the same file
    return keys


def shared(new: Set[str], area: Set[str]) -> Set[str]:
    """The files both sides name (a folder named on one side covers the files under it on the other)."""
    a, b = _keys(new), _keys(area)
    hit = {k for k in a & b}
    for x in new:
        for y in area:
            if '/' in x and '/' in y and (y.startswith(x.rstrip('/') + '/') or x.startswith(y.rstrip('/') + '/')):
                hit.add(min(x, y, key=len))
    return {h[5:] if h.startswith('file:') else h for h in hit}


def tracked(repo: str) -> Callable[[str], bool]:
    """Whether a named path really is in the repo: its tracked files in this machine's checkout (~/Workspace/<name>). A repo name
    (owner/repo) or a path from another project is not. With no checkout, only names with a file extension count."""
    root = Path('~/Workspace').expanduser() / repo.split('/')[-1]
    try:
        files = subprocess.run(['git', '-C', str(root), 'ls-files'], capture_output=True, text=True, timeout=30).stdout.split()
    except (OSError, subprocess.SubprocessError):
        files = []
    hubs = hub_files(root)
    if not files:
        return lambda p: bool(re.search(r'\.' + EXT + r'$', p)) and p.rsplit('/', 1)[-1].lower() not in hubs
    full = {f.lower() for f in files}
    names = [f.rsplit('/', 1)[-1].lower() for f in files]
    bases = {b for b in names if names.count(b) == 1}       # a bare name counts only when one file has it (SKILL.md is in many folders)
    dirs = {d.lower() for f in files for d in ['/'.join(f.split('/')[:k]) for k in range(1, f.count('/') + 1)]}
    def known(p):
        low = p.lower()
        if low.rsplit('/', 1)[-1] in GENERIC or low in hubs or low.rsplit('/', 1)[-1] in hubs or low in dirs and any(h.startswith(low + '/') for h in hubs) and \
                sum(1 for f in full if f.startswith(low + '/')) <= len([h for h in hubs if h.startswith(low + '/')]):
            return False
        return low in full or low in dirs or ('/' not in p and low in bases) or any(f.endswith('/' + low) for f in full if '/' in p)
    return known


HUB_SHARE = 0.15       # a file in 15% or more of the last commits is a hub: every task touches it, so sharing it says nothing
HUB_COMMITS = 100


def hub_files(root: Path) -> Set[str]:
    """The repo's hub files (bin/dispatch, dispatcher.yaml, AGENTS.md in software-factory), full paths and bare names, from git log."""
    try:
        out = subprocess.run(['git', '-C', str(root), 'log', f'-{HUB_COMMITS}', '--no-merges', '--name-only', '--format=format:@@'],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return set()
    commits = [set(c.split()) for c in out.split('@@') if c.strip()]
    if len(commits) < 20:
        return set()
    counts = {}
    for c in commits:
        for f in c:
            counts[f] = counts.get(f, 0) + 1
    hubs = {f.lower() for f, n in counts.items() if n / len(commits) >= HUB_SHARE}
    return hubs | {h.rsplit('/', 1)[-1] for h in hubs}


def is_new(task, tasks=()) -> bool:
    """A new issue the fold check reads. The owner's `separate` label and a design issue's planned children (it names its parent, or an
    open issue lists it on a '- #n' line) are never folded: they run as their own task (sf#686, ADR 0030)."""
    from .ledger import planned_child
    return (not task.workers and task.step == 'grill' and not task.stopped and not getattr(task, 'separate', False)
            and not getattr(task, 'signal', False)      # one ticket per production error, built on its own (sf#830)
            and not planned_child(task, tasks))


def folds(task) -> int:
    return len([n for n in str(task.artifacts.get('folded') or '').split(',') if n])


def target(task, tasks, pr_files=lambda t: (), known=lambda p: True) -> Optional[Tuple[object, Set[str]]]:
    """The open task in the same repo this one belongs to, and the files they share; None when it is its own task. Only paths that exist
    in the repo count (known), and only a real task in flight (a worker, a step that can take scope, fewer than MAX_FOLDS folds)."""
    mine = {p for p in paths(f'{task.title}\n{task.body}') if known(p)}
    if not mine:
        return None
    best = None
    parents = {int(n) for n in re.findall(r'#(\d+)', f'{task.title}\n{task.body}')}
    for t in tasks:
        if t.number in parents:         # a /to-tickets ticket naming its parent is a planned split (ADR 0019): it stays its own task
            continue
        if t.id == task.id or t.repo != task.repo or t.stopped or not t.workers or t.step not in OPEN_STEPS or folds(t) >= MAX_FOLDS:
            continue
        area = {p for p in paths(f'{t.title}\n{t.body}') if known(p)} | set(pr_files(t) or ())
        both = shared(mine, area)
        if both and (best is None or len(both) > len(best[1])):
            best = (t, both)
    return best


def candidates(task, tasks) -> list:
    """The open tasks in the same repo that could take this one's scope (the filters of target, without the shared files)."""
    parents = {int(n) for n in re.findall(r'#(\d+)', f'{task.title}\n{task.body}')}
    return [t for t in tasks if t.id != task.id and t.repo == task.repo and t.number not in parents and not t.stopped and t.workers
            and t.step in OPEN_STEPS and folds(t) < MAX_FOLDS]


GUESSED = 'the same change ('     # bin/dispatch guess_fold: no file named yet, the cheap model's reason stands in for the files


def why(files) -> str:
    """'it changes the same files: a, b' from code, or 'it is the same change: <reason>' from the classifier."""
    guessed = [f for f in files if f.startswith(GUESSED)]
    if guessed:
        return f'it is the same change: {guessed[0][len(GUESSED):].rstrip(")")}'
    return f'it changes the same files: {", ".join(sorted(files)[:6])}'


def note_for_target(task, files) -> str:
    return (f'Folded in from #{task.number} ({why(files)}). One task, one PR '
            f'(owner, 5 Dec 2026).\n\n**{task.title}**\n\n{task.body}')


def note_for_new(into, files) -> str:
    return (f'Folded into #{into.number} ({why(files)}), so this is done there, in the same thread '
            f'and PR. Add the `separate` label and reopen to run it as its own task.')


def message_for_thread(into, task) -> str:
    return (f'Task {into.id}: more scope was folded into your task from #{task.number}, "{task.title}" (it changes the same files). '
            f'Read it on #{into.number}. If it changes the design you agreed with the owner, add it as one round on your design session '
            f'page; otherwise build it into the same PR. #{task.number} is closed.\n')
