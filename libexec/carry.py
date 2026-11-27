"""Skip unchanged (sf#320, token retro 3): a main merge that leaves a PR's own diff alone keeps its gate, its captures and its UI review.

Owner, 2026-11-20: "every main merge -> rebase SHOULD NOT CAUSE A RE-REVIEW OR RE-GATE". Merge queues gate a change once on top of the
queue, and Chromatic's TurboSnap carries a baseline whose files did not change; this does the same per change id (`change_of` below:
`git patch-id --stable` of the PR's diff over its merge base).

The machine keeps, per project under the gate cache (SHIP_GATE_CACHE, "off" turns this off too):
  change-<id>.json        the last passed full gate of that change: its commit, merge base, files and steps
  change-<id>.ui/         the captured pairs and the ui-review.md the UI reviewer shipped, with ui.json (commit, merge base)
  change-<id>.review/     the reviewer agent's last answer on that change (review.json: verdict, the Must-Fix review, which reviewer)
                          and what it wrote beside it (system.md graphs, drift.json, screens); a new head with the same change id
                          reuses it on any merge base and runs no reviewer (token retro 3: a rebase never reruns the reviewer)
A later head with the same change id on a merge base that main moved forward from the stored one reuses them; `moved()` is what main
changed in between, and the callers decide what that move touches (bin/ship gate for the steps, the ticket run's capture for ui.globs).
"""

import fnmatch
import hashlib
import json
import os
import re
import shutil
import subprocess
from pathlib import Path


def git(*args, cwd=None):
    # Paths as they are, never quoted: a quoted non-ASCII name would match no glob (core.quotePath).
    done = subprocess.run(['git', '-c', 'core.quotePath=false', *args], cwd=cwd, capture_output=True, text=True, check=False)
    return done.stdout.strip() if done.returncode == 0 else ''


def patch_id(patch, cwd=None):
    """`git patch-id --stable` of a diff (bytes): the same for the same change wherever it sits, line numbers and context aside."""
    if not patch:
        return None
    done = subprocess.run(['git', 'patch-id', '--stable'], input=patch, cwd=cwd, capture_output=True, check=False)
    return (done.stdout.decode().split() or [None])[0]


def change_of(base, head='HEAD', cwd=None):
    """{mergeBase, changeId, files} of `head` against `base`: the PR's own diff, whatever main did since."""
    merge_base = git('merge-base', head, base, cwd=cwd)
    if not merge_base:
        return {'mergeBase': None, 'changeId': None, 'files': []}
    patch = subprocess.run(['git', 'diff', '--binary', merge_base, head], cwd=cwd, capture_output=True, check=False).stdout
    change_id = patch_id(patch, cwd)
    files = [name for name in git('diff', '--name-only', '--no-renames', merge_base, head, cwd=cwd).split('\n') if name]
    return {'mergeBase': merge_base, 'changeId': change_id or 'empty', 'files': files}


def expand(glob):
    """A glob's brace alternatives ({a,b}), which fnmatch does not know; None when its braces do not pair."""
    if glob.count('{') != glob.count('}'):
        return None
    found = re.search(r'\{([^{}]*)\}', glob)
    if not found:
        return [glob]
    out = []
    for choice in found.group(1).split(','):
        more = expand(glob[: found.start()] + choice + glob[found.end() :])
        if more is None:
            return None
        out += more
    return out


def ui_path(path, globs):
    """Whether `path` is a UI file under ship.json `ui.globs`: fnmatch (whose * crosses /) over each brace alternative, and `**/` also
    matching no folder. A glob that does not parse counts as matching, so a doubt never carries a screen."""
    for glob in globs or []:
        alternatives = expand(glob)
        if alternatives is None:
            return True
        for one in alternatives:
            if fnmatch.fnmatchcase(path, one) or fnmatch.fnmatchcase(path, one.replace('**/', '')):
                return True
    return False


def enabled():
    return os.environ.get('SHIP_GATE_CACHE') != 'off'


def cache_dir():
    """Where this machine keeps passed gates, shared by every worktree of every project."""
    configured = os.environ.get('SHIP_GATE_CACHE')
    return Path(configured if configured and configured != 'off' else Path.home() / '.dsh' / 'state' / 'gate-cache')


def project_dir():
    """This project's folder in the cache, named by its origin (else its shared git directory, which every worktree of it names)."""
    origin = git('remote', 'get-url', 'origin') or git('rev-parse', '--path-format=absolute', '--git-common-dir')
    return cache_dir() / hashlib.sha256(origin.encode()).hexdigest()[:16]


def usable(change):
    return enabled() and bool(change.get('changeId')) and change['changeId'] != 'empty' and bool(change.get('mergeBase'))


def moved(earlier_base, base):
    """The files main changed from `earlier_base` to `base`, or None when `base` does not descend from it (a rebase onto another line, or
    an unknown commit): then nothing is carried."""
    if not earlier_base or not base:
        return None
    if subprocess.run(['git', 'merge-base', '--is-ancestor', earlier_base, base], capture_output=True, check=False).returncode != 0:
        return None
    return [name for name in git('diff', '--name-only', '--no-renames', earlier_base, base).split('\n') if name]


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(value, indent=1))
    tmp.replace(path)


def read_json(path):
    try:
        found = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return found if isinstance(found, dict) else None


def gate_path(change_id):
    return project_dir() / f'change-{change_id}.json'


def earlier_gate(change):
    """The passed full gate stored for this change on an older merge base that main moved forward from, with `moved`, or None."""
    if not usable(change):
        return None
    stored = read_json(gate_path(change['changeId']))
    if not stored or not stored.get('ok') or stored.get('mergeBase') == change['mergeBase']:
        return None
    files = moved(stored.get('mergeBase'), change['mergeBase'])
    return None if files is None else {**stored, 'moved': files}


def keep_gate(change, result):
    """Stores a passed full gate under its change id."""
    if usable(change) and result.get('ok'):
        write_json(gate_path(change['changeId']), {**result, 'mergeBase': change['mergeBase'], 'files': change['files']})


def ui_dir(change_id):
    return project_dir() / f'change-{change_id}.ui'


def earlier_ui(change):
    """The shipped UI review and pairs stored for this change on an older merge base main moved forward from, with `moved`, or None."""
    if not usable(change):
        return None
    folder = ui_dir(change['changeId'])
    stored = read_json(folder / 'ui.json')
    if not stored or stored.get('mergeBase') == change['mergeBase'] or not (folder / 'ui-review.md').exists():
        return None
    files = moved(stored.get('mergeBase'), change['mergeBase'])
    return None if files is None else {**stored, 'folder': folder, 'moved': files}


def keep_ui(change, report, commit):
    """Stores a report's pairs and its shipped ui-review.md under the change id."""
    if not usable(change):
        return
    folder = ui_dir(change['changeId'])
    shutil.rmtree(folder, ignore_errors=True)
    (folder / 'pairs').mkdir(parents=True)
    for image in (Path(report) / 'pairs').glob('*.png'):
        shutil.copy2(image, folder / 'pairs' / image.name)
    shutil.copy2(Path(report) / 'ui-review.md', folder / 'ui-review.md')
    write_json(folder / 'ui.json', {'commit': commit, 'mergeBase': change['mergeBase'], 'changeId': change['changeId']})


def carry_ui(earlier, report, commit, change_id):
    """Copies the stored pairs into `report` and writes its ui-review.md for `commit`, saying where it was carried from. Returns the pairs."""
    pairs_dir = Path(report) / 'pairs'
    pairs_dir.mkdir(parents=True, exist_ok=True)
    for image in (earlier['folder'] / 'pairs').glob('*.png'):
        shutil.copy2(image, pairs_dir / image.name)
    text = (earlier['folder'] / 'ui-review.md').read_text()
    lines = [line for line in text.splitlines() if not line.startswith(('commit:', 'carried-from:', 'change:'))]
    header = [f'commit: {commit}', f'carried-from: {earlier["commit"]}', f'change: {change_id}']
    target = Path(report) / 'ui-review.md'
    tmp = target.with_name(f'.ui-review.{os.getpid()}.tmp')
    tmp.write_text('\n'.join(header + lines).strip() + '\n')
    tmp.replace(target)
    return sorted(path.name[: -len('-after.png')] for path in pairs_dir.glob('*-after.png'))


# The reviewer's answer per change id (token retro 3): a new head with the same patch-id reuses it and runs no agent ------------------

REVIEW_FILES = ('system.md', 'graphs.json', 'graphs.mmd', 'drift.json', 'screens.yaml')
REVIEW_DIRS = ('screens', 'built', 'reference')


def review_dir(change_id):
    return project_dir() / f'change-{change_id}.review'


def committed():
    """Whether the change id covers all the work: no tracked file differs from HEAD, so the reviewer read nothing the id leaves out."""
    done = subprocess.run(['git', 'status', '--porcelain', '--untracked-files=no'], capture_output=True, text=True, check=False)
    return done.returncode == 0 and not done.stdout.strip()


def keep_review(change, record, scratch):
    """Stores a reviewer's answer under the change id: `record` ({verdict, review, step, head, ...}) as review.json, and what the
    reviewer wrote into `scratch` beside its summary (the graphs, the drift list, the screens). Returns the folder, or None."""
    if not usable(change):
        return None
    folder = review_dir(change['changeId'])
    tmp = folder.with_name(f'{folder.name}.{os.getpid()}.tmp')
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    scratch = Path(scratch)
    for name in REVIEW_FILES:
        if (scratch / name).is_file():
            shutil.copy2(scratch / name, tmp / name)
    for name in REVIEW_DIRS:
        if (scratch / name).is_dir():
            shutil.copytree(scratch / name, tmp / name)
    write_json(tmp / 'review.json', {**record, 'changeId': change['changeId'], 'mergeBase': change['mergeBase']})
    shutil.rmtree(folder, ignore_errors=True)
    tmp.replace(folder)
    return folder


def earlier_review(change, step=None):
    """The answer stored for this change id ({verdict, review, ...} with `folder`), whatever main did since, or None. `step` names the
    reviewer the caller would run (review or review-ui): an answer from the other one is not reused."""
    if not usable(change):
        return None
    folder = review_dir(change['changeId'])
    stored = read_json(folder / 'review.json')
    if not stored or stored.get('verdict') not in ('approved', 'findings') or not stored.get('review'):
        return None
    if step and stored.get('step') and stored['step'] != step:
        return None
    return {**stored, 'folder': folder}


def restore_review(earlier, scratch):
    """Puts the stored graphs, drift list and screens back into `scratch`, replacing what an earlier round left there."""
    scratch = Path(scratch)
    scratch.mkdir(parents=True, exist_ok=True)
    for name in REVIEW_FILES:
        (scratch / name).unlink(missing_ok=True)
        if (earlier['folder'] / name).is_file():
            shutil.copy2(earlier['folder'] / name, scratch / name)
    for name in REVIEW_DIRS:
        shutil.rmtree(scratch / name, ignore_errors=True)
        if (earlier['folder'] / name).is_dir():
            shutil.copytree(earlier['folder'] / name, scratch / name)
