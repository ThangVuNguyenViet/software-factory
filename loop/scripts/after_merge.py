"""What happens on the Mac after the owner presses Merge, by code, so no agent turn follows a merge.

For the merged PR's branch it finds the worktree in that repository's checkout on this Mac, records the merge beside the branch's ship
review (merged.json: the commit that merged, the commit the review showed), keeps a copy of that review folder in the main checkout, and
removes the worktree and its branch when nothing would be lost: no uncommitted change, nothing unpushed, no open PR from the branch, no
.env inside, and no process working in it. Otherwise it keeps the worktree and says why. A worktree AO made (under AO's data folder) is
AO's: its session's end removes it, so it is never removed here. LOOP_DRY=1 records nothing and removes nothing.
"""
import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path

from loop import ROOT

# Where AO keeps its sessions' worktrees: AO_DATA_DIR, else ~/.ao/data.
AO_WORKTREES = Path(os.environ.get('AO_DATA_DIR') or Path.home() / '.ao/data') / 'worktrees'


def run(*command, cwd=None):
    return subprocess.run(command, text=True, capture_output=True, cwd=cwd)


def repo_slug(checkout):
    url = run('git', '-C', str(checkout), 'remote', 'get-url', 'origin').stdout.strip()
    return re.sub(r'\.git$', '', re.sub(r'^(git@github\.com:|https://github\.com/)', '', url))


def checkout_for(repo, root=ROOT):
    """The main checkout of `repo` on this Mac: this one, or a sibling of it named after the repository. A worktree counts as its main checkout."""
    common = run('git', '-C', str(root), 'rev-parse', '--path-format=absolute', '--git-common-dir').stdout.strip()
    main = Path(common).parent if common else root
    for candidate in (main, main.parent / repo.split('/')[-1]):
        if (candidate / '.git').exists() and repo_slug(candidate).lower() == repo.lower():
            return candidate
    return None


def find_worktree(listing, branch):
    """The worktree path whose branch is `branch` in `git worktree list --porcelain` output, skipping the main checkout."""
    for block in listing.split('\n\n')[1:]:
        path = re.search(r'^worktree (.+)$', block, re.M)
        name = re.search(r'^branch refs/heads/(.+)$', block, re.M)
        if path and name and name.group(1) == branch and 'prunable' not in block:
            return path.group(1)
    return None


def report_folder(path, branch):
    """The ship review folder prepare.py makes for `branch` (plans/reports/ship-<slug>)."""
    return Path(path) / 'plans/reports' / f"ship-{re.sub(r'[^a-zA-Z0-9]+', '-', branch).strip('-')}"


def ao_managed(path, worktrees=AO_WORKTREES):
    return Path(path).resolve().is_relative_to(Path(worktrees).resolve())


def reasons_to_keep(dirty, unpushed, open_prs, has_env, in_use, ao=False):
    """Why a merged branch's worktree must stay; empty means removing it loses nothing."""
    reasons = ['AO manages it and removes it when its session ends'] if ao else []
    if dirty:
        reasons.append('it has uncommitted changes')
    if unpushed:
        reasons.append('it has commits on no remote')
    if open_prs:
        reasons.append(f"its branch still has open PR {', '.join(str(n) for n in open_prs)}")
    if has_env:
        reasons.append('it holds a .env file')
    if in_use:
        reasons.append('a process is working in it')
    return reasons


def in_use(path):
    listed = run('lsof', '-a', '-d', 'cwd', '-F', 'n').stdout.splitlines()
    return any(line[1:] == path or line[1:].startswith(path + '/') for line in listed if line.startswith('n'))


def record(folder, pull, keep_in):
    """Writes merged.json into the review folder and copies the folder to `keep_in`. Returns what the owner should hear."""
    request = folder / 'request.json'
    if not request.exists():
        return {'reviewed': None}
    reviewed = json.loads(request.read_text())['commit']
    head = pull['headRefOid']
    (folder / 'merged.json').write_text(json.dumps({'commit': head, 'merge': pull['mergeCommit']['oid'], 'reviewed': reviewed,
                                                    'at': datetime.now(timezone.utc).isoformat(timespec='seconds')}) + '\n')
    kept = keep_in / folder.name
    if kept.resolve() != folder.resolve():
        shutil.copytree(folder, kept, dirs_exist_ok=True)
    return {'reviewed': reviewed, 'merged_head': head, 'matches': head == reviewed, 'kept_at': str(kept)}


def after_merge(repo, pr):
    dry = bool(os.environ.get('LOOP_DRY'))
    shown = run('gh', 'pr', 'view', str(pr), '--repo', repo, '--json', 'state,headRefName,headRefOid,mergeCommit')
    if shown.returncode:
        return {'error': shown.stderr.strip()[-300:]}
    pull = json.loads(shown.stdout)
    if pull['state'] != 'MERGED':
        return {'error': f"PR {pr} is {pull['state'].lower()}, not merged"}
    branch = pull['headRefName']
    checkout = checkout_for(repo)
    if not checkout:
        return {'branch': branch, 'worktree': None, 'note': f'no checkout of {repo} on this Mac'}
    path = find_worktree(run('git', '-C', str(checkout), 'worktree', 'list', '--porcelain').stdout, branch)
    if not path:
        return {'branch': branch, 'worktree': None}
    outcome = {'branch': branch, 'worktree': path}
    folder = report_folder(path, branch)
    if folder.exists() and not dry:
        outcome['record'] = record(folder, pull, checkout / 'plans/reports')
    opened = run('gh', 'pr', 'list', '--repo', repo, '--head', branch, '--state', 'open', '--json', 'number')
    keep = reasons_to_keep(
        dirty=bool(run('git', '-C', path, 'status', '--porcelain').stdout.strip()),
        unpushed=bool(run('git', '-C', path, 'log', '--oneline', 'HEAD', '--not', '--remotes').stdout.strip()),
        open_prs=[p['number'] for p in json.loads(opened.stdout or '[]')] if opened.returncode == 0 else ['(could not ask GitHub)'],
        has_env=any(Path(path).glob('.env*')),
        in_use=in_use(path),
        ao=ao_managed(path),
    )
    if keep:
        outcome['kept'] = keep
    elif dry:
        outcome['would_remove'] = True
    else:
        removed = run('git', '-C', str(checkout), 'worktree', 'remove', path)
        outcome['removed'] = removed.returncode == 0 or removed.stderr.strip()[-300:]
        if removed.returncode == 0:
            # Its commits are on the remote (nothing unpushed), so the local branch name is all that goes.
            run('git', '-C', str(checkout), 'branch', '-D', branch)
    return outcome


def merge_lines(outcome):
    """The after-merge part of the comment on the merged PR."""
    lines = []
    seen = (outcome or {}).get('record') or {}
    if seen.get('reviewed'):
        if seen['matches']:
            lines.append(f"It merged the commit you reviewed (`{seen['reviewed'][:9]}`).")
        else:
            lines.append(f"It merged `{seen['merged_head'][:9]}`, not the reviewed `{seen['reviewed'][:9]}`: the commits after the review merged unreviewed.")
    if outcome and outcome.get('removed') is True:
        lines.append(f"Its worktree is removed: `{outcome['worktree']}`.")
    elif outcome and outcome.get('kept'):
        lines.append(f"Its worktree stays because {' and '.join(outcome['kept'])}: `{outcome['worktree']}`.")
    elif outcome and outcome.get('error'):
        lines.append(f"After-merge cleanup did not run: {outcome['error']}.")
    return lines
