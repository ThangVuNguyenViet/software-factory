"""Which Pane holds a branch (sf#342): Pane keeps one Pane per branch (`panes create --branch` refuses a branch another Pane has
checked out, ERR_RUNPANE_BRANCH_HAS_PANE), so a ticket's work is found by its PR's head branch, and a start opens in that Pane or is
refused, never on a second branch.

`runpane panes list --json` names each Pane's worktree, not its branch: the branch is the one checked out there. Pane being down
or answering in a shape this does not read finds no holder; Pane itself still refuses a duplicate when a Pane is made on the branch.
SF_RUNPANE, then PANE_RUNPANE_BIN, names runpane (the tests use a fake).
"""

import json
import os
import subprocess


def runpane_bin():
    return os.environ.get('SF_RUNPANE') or os.environ.get('PANE_RUNPANE_BIN') or 'runpane'


def panes(repo=None):
    """Pane's panes as dicts ([] when Pane cannot be read), limited to one saved repository when `repo` (id or selector) is given."""
    args = [runpane_bin(), 'panes', 'list', '--json'] + (['--repo', str(repo)] if repo is not None else [])
    try:
        done = subprocess.run(args, capture_output=True, text=True, check=False, timeout=60)
        data = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0]
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return []
    listed = data.get('panes') if isinstance(data, dict) else data
    return [pane for pane in listed or [] if isinstance(pane, dict)]


def git(folder, *args):
    try:
        done = subprocess.run(['git', '-C', str(folder), *args], capture_output=True, text=True, check=False, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ''
    return done.stdout.strip() if done.returncode == 0 else ''


def of_slug(folder, slug):
    """Whether the worktree's origin is GitHub repository `slug` (owner/name)."""
    url = git(folder, 'remote', 'get-url', 'origin').lower().removesuffix('.git').rstrip('/')
    return url.endswith('/' + slug.lower()) or url.endswith(':' + slug.lower())


def holder(branch, repo=None, slug=None, skip=None):
    """The Pane with `branch` checked out ({'id', 'name', 'worktreePath'}), or None. `repo` limits the lookup to one saved
    repository; `slug` to worktrees whose origin is that GitHub repository; `skip` is a Pane id to leave out (the caller's own)."""
    if not branch:
        return None
    for pane in panes(repo):
        pane_id = pane.get('id') or pane.get('paneId')
        folder = pane.get('worktreePath') or pane.get('worktree') or pane.get('path')
        if not folder or pane_id == skip or not os.path.isdir(folder):
            continue
        if git(folder, 'branch', '--show-current') != branch or (slug and not of_slug(folder, slug)):
            continue
        return {'id': pane_id, 'name': pane.get('name') or pane_id, 'worktreePath': folder}
    return None


def live(pane_id):
    """Whether a profile run is still going in Pane `pane_id` (unknown counts as live: never take a branch from working hands)."""
    try:
        done = subprocess.run([runpane_bin(), 'profiles', 'runs', '--json'], capture_output=True, text=True, check=False, timeout=60)
        runs = json.JSONDecoder().raw_decode(done.stdout.lstrip())[0].get('runs')
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        return True
    if not isinstance(runs, list):
        return True
    return any(run.get('paneId') == pane_id and run.get('state') not in ('ended', 'failed') for run in runs if isinstance(run, dict))


def kept(branch, pane, pr=None):
    """Why `pane` keeps `branch` from a new run of the same work, or None when it may hand it over: a Pane with a live run, or with
    uncommitted or unpushed work, keeps its branch."""
    folder = pane['worktreePath']
    if live(pane['id']):
        return refusal(branch, pane, pr) + '; a run is still going there'
    if git(folder, 'status', '--porcelain'):
        return refusal(branch, pane, pr) + '; it has uncommitted changes'
    if not git(folder, 'rev-parse', '--abbrev-ref', '@{upstream}'):
        return refusal(branch, pane, pr) + '; its branch tracks no remote branch, so its commits may not be pushed'
    if git(folder, 'rev-list', '--count', '@{upstream}..HEAD') != '0':
        return refusal(branch, pane, pr) + '; it has commits not pushed'
    return None


def take(branch, pane, pr=None):
    """Hand `branch` over from a finished, clean `pane` to a new run of the same work, or say why not. The old Pane's worktree is
    detached at the same commit and stays, so the branch still has one Pane: the new run's. Returns None when handed over."""
    why = kept(branch, pane, pr)
    if why:
        return why
    subprocess.run(['git', '-C', pane['worktreePath'], 'checkout', '-q', '--detach'], capture_output=True, check=False)
    if git(pane['worktreePath'], 'branch', '--show-current') == branch:
        return refusal(branch, pane, pr) + '; it could not be detached from the branch'
    return None


def refusal(branch, pane, pr=None):
    """Pane's own words for a branch that already has a Pane, naming it and the next step."""
    whose = f"PR #{pr}'s branch {branch}" if pr else f'branch {branch}'
    return (
        f'{whose} already has Pane "{pane["name"]}" ({pane["id"]}): one Pane per branch. Continue there as a new tab '
        f'(runpane panels create --pane {pane["id"]} ...), or archive that Pane before starting again'
    )


def continue_on(branch, worktree, pr=None, repo=None, own_pane=None):
    """Put this run's worktree on `branch`, the ticket's open PR branch, so the run continues that PR and never makes a second
    branch. Another Pane holding the branch hands it over when it is finished and clean, else this says why not (None on success).
    `repo` limits the Pane lookup to one saved repository; `own_pane` is this run's Pane, which never refuses itself."""
    if git(worktree, 'branch', '--show-current') == branch:
        return None
    pane = holder(branch, repo=repo, skip=own_pane or os.environ.get('PANE_SESSION_ID'))
    if pane:
        why = take(branch, pane, pr)
        if why:
            return why
    subprocess.run(['git', '-C', str(worktree), 'fetch', '-q', 'origin', branch], capture_output=True, check=False)
    done = subprocess.run(
        ['git', '-C', str(worktree), 'checkout', '-q', '-B', branch, f'origin/{branch}'], capture_output=True, text=True, check=False
    )
    if git(worktree, 'branch', '--show-current') != branch:
        whose = f"PR #{pr}'s branch {branch}" if pr else f'branch {branch}'
        return f'could not check out {whose}: {(done.stderr or done.stdout).strip()[-400:]}'
    return None
