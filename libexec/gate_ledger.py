"""Why each gate ran (sf#319): one line per `bin/ship gate` call, keyed by repo, branch, PR and head, with the change it checked and the
cause. The machine history (ship-gate.lock.history.jsonl) keeps only what the queue needs and is trimmed; this file is never trimmed by a
gate, so a retro can count a day of gates per PR.

A change id is `git patch-id --stable` of the PR's own diff over its merge base: a main merge that leaves the PR's diff alone keeps it,
a fix changes it. Causes, against the last gate of the same kind (static or full) of the same branch, else of the same change:
  first       no earlier gate of this branch or change
  fix         the change id differs from the last gate's
  main-merge  the same change id on a new merge base: only main moved under the PR
  rerun       the same head, or the same change on the same base (a reworded commit, a retry)
`ran` says what the call did: full, static, carried (only main moved, sf#320: static steps ran, the rest carried), cached,
train-passed, waits-for-train, markdown or unrunnable. A full run of a main merge says `mainTouchedChange` when main's move touched a file
the change touches (or ship.json), which is the one reason it may run the full suite again.
"""

import json
import os
import re
import subprocess
import time
from pathlib import Path

DEFAULT_MAX_RUNS = 4
# Runs that executed the project's steps or a heavy command (`ship gate-run`: a capture's builds, an install); the others answered
# from an earlier result.
EXECUTED = ('full', 'static', 'gate-run')


def path():
    """SHIP_GATE_CAUSES, else ship-gate.causes.jsonl beside the machine gate's lock (SHIP_GATE_LOCK)."""
    if os.environ.get('SHIP_GATE_CAUSES'):
        return Path(os.environ['SHIP_GATE_CAUSES'])
    lock = Path(os.environ.get('SHIP_GATE_LOCK') or Path.home() / '.dsh/state/ship-gate.lock')
    return lock.with_name('ship-gate.causes.jsonl')


def git(*args, stdin=None):
    done = subprocess.run(['git', '-c', 'core.quotePath=false', *args], input=stdin, capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ''


def change_of(base):
    """{mergeBase, changeId, files} of HEAD against `base`: the PR's own diff, whatever main did since."""
    merge_base = git('merge-base', 'HEAD', base)
    if not merge_base:
        return {'mergeBase': None, 'changeId': None, 'files': []}
    patch = subprocess.run(['git', 'diff', '--binary', merge_base, 'HEAD'], capture_output=True, check=False).stdout
    change_id = None
    if patch:
        done = subprocess.run(['git', 'patch-id', '--stable'], input=patch, capture_output=True, check=False)
        change_id = (done.stdout.decode().split() or [None])[0]
    files = [name for name in git('diff', '--name-only', '--no-renames', merge_base, 'HEAD').split('\n') if name]
    return {'mergeBase': merge_base, 'changeId': change_id or 'empty', 'files': files}


def read(since=None, file=None):
    """The ledger's lines, oldest first, at or after `since` (epoch seconds)."""
    file = file or path()
    try:
        text = file.read_text()
    except OSError:
        return []
    lines = []
    for line in text.splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and (since is None or float(entry.get('at') or 0) >= since):
            lines.append(entry)
    return lines


def key_of(entry):
    """What one change is counted under: its PR, else its branch, else its change id (a detached rebase worktree)."""
    if entry.get('pr'):
        return f'PR {entry["pr"]}'
    if entry.get('branch') and entry['branch'] != 'HEAD':
        return entry['branch']
    return f'change {(entry.get("changeId") or "?")[:12]}'


def cause(entry, earlier):
    """first, fix, main-merge or rerun, for `entry` against the earlier lines (oldest first)."""
    same_kind = [
        e for e in earlier
        if e.get('repo') == entry.get('repo') and bool(e.get('static')) == bool(entry.get('static'))
        and (e.get('ran') == 'gate-run') == (entry.get('ran') == 'gate-run') and e.get('label') == entry.get('label')
    ]  # fmt: skip
    mine = [
        e for e in same_kind
        if (entry.get('pr') and str(e.get('pr')) == str(entry['pr']))
        or (entry.get('branch') not in (None, 'HEAD') and e.get('branch') == entry['branch'])
    ]  # fmt: skip
    if not mine:
        mine = [e for e in same_kind if entry.get('changeId') and e.get('changeId') == entry['changeId']]
    if not mine:
        return 'first'
    last = mine[-1]
    if last.get('head') == entry.get('head'):
        return 'rerun'
    if last.get('changeId') != entry.get('changeId'):
        return 'fix'
    return 'main-merge' if last.get('mergeBase') != entry.get('mergeBase') else 'rerun'


def record(entry, file=None):
    """Appends `entry` with its cause and time; returns it. A ledger that cannot be written never stops a gate."""
    file = file or path()
    entry = {'at': time.time(), **entry}
    entry['cause'] = cause(entry, read(file=file))
    try:
        file.parent.mkdir(parents=True, exist_ok=True)
        with open(file, 'a') as out:
            out.write(json.dumps(entry) + '\n')
    except OSError:
        pass
    return entry


def repo_slug():
    """owner/name of the origin on GitHub (SHIP_REPO overrides it), or None."""
    if os.environ.get('SHIP_REPO'):
        return os.environ['SHIP_REPO']
    url = git('remote', 'get-url', 'origin')
    slug = re.sub(r'\.git$', '', re.sub(r'^(git@github\.com:|https://github\.com/|ssh://git@github\.com/)', '', url))
    return slug if slug and slug != url else None


def default_base():
    """What a change is measured against when the caller names nothing: SHIP_BASE, origin's default branch, origin/main, else main."""
    return (
        os.environ.get('SHIP_BASE')
        or git('symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
        or ('origin/main' if git('rev-parse', '--verify', '-q', 'origin/main') else 'main')
    )


def record_heavy(label, pr=None, ok=None):
    """The ledger line of one `ship gate-run` (a capture, an install), for the checkout it ran in. Never raises."""
    try:
        base = default_base()
        change = change_of(base)
        branch = git('rev-parse', '--abbrev-ref', 'HEAD') or None
        return record(
            {
                'repo': repo_slug(), 'branch': branch, 'pr': str(pr) if pr else None, 'head': git('rev-parse', 'HEAD'), 'base': base,
                **{name: value for name, value in change.items() if name != 'files'}, 'files': len(change['files']),
                'static': False, 'ran': 'gate-run', 'label': label, **({'ok': ok} if ok is not None else {}),
            }
        )  # fmt: skip
    except Exception:  # noqa: BLE001 - the ledger never stops a run
        return None


def summary(lines, max_runs=DEFAULT_MAX_RUNS):
    """One row per repo and change key: runs that executed steps, every call, counts by cause and by what ran, and the problems."""
    rows = {}
    for entry in lines:
        row = rows.setdefault(
            (entry.get('repo') or '?', key_of(entry)),
            {'repo': entry.get('repo') or '?', 'key': key_of(entry), 'calls': 0, 'executed': 0, 'causes': {}, 'ran': {}, 'heads': set()},
        )
        row['calls'] += 1
        row['heads'].add(entry.get('head'))
        ran = entry.get('ran') or '?'
        row['ran'][ran] = row['ran'].get(ran, 0) + 1
        if ran in EXECUTED:
            row['executed'] += 1
            row['causes'][entry.get('cause') or '?'] = row['causes'].get(entry.get('cause') or '?', 0) + 1
        if ran == 'full' and entry.get('cause') == 'main-merge' and not entry.get('mainTouchedChange'):
            row.setdefault('fullMainMerges', []).append(entry.get('head'))
    out = []
    for row in rows.values():
        row['heads'] = len(row['heads'])
        row['warnings'] = [f'{row["executed"]} gate runs, over {max_runs}'] if row['executed'] > max_runs else []
        row['failures'] = [f'a main merge alone ran the full gate on {(head or "?")[:9]}' for head in row.get('fullMainMerges', [])]
        out.append(row)
    return sorted(out, key=lambda row: (-row['executed'], row['repo'], row['key']))


def table(rows):
    """The rows as a Markdown table, the gate count per change with its causes."""
    lines = ['| Repo | PR or branch | Gate runs | Causes | Calls (what ran) | Problems |', '| --- | --- | --- | --- | --- | --- |']
    for row in rows:
        causes = ', '.join(f'{name} {count}' for name, count in sorted(row['causes'].items())) or '-'
        ran = ', '.join(f'{name} {count}' for name, count in sorted(row['ran'].items()))
        problems = '; '.join(row['failures'] + row['warnings']) or '-'
        lines.append(f'| {row["repo"]} | {row["key"]} | {row["executed"]} | {causes} | {row["calls"]} ({ran}) | {problems} |')
    return '\n'.join(lines)


def runs_for(entry, since, file=None):
    """How many gates that executed steps the change of `entry` had since `since`."""
    return sum(
        1 for e in read(since, file) if e.get('repo') == entry.get('repo') and key_of(e) == key_of(entry) and e.get('ran') in EXECUTED
    )
