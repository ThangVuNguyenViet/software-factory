"""Merge promotion for a project's saved UI baseline (docs/research/ui-baseline-and-screen-map.md): when the owner merges, the reviewed
after images of the screens the diff touched become the baseline, in one commit on the PR branch that rides in the merge. The dispatcher
runs it as its own step before the merge, for a PR with screen pairs (dispatcher/merge.py, sf#782):

  ui_baseline.py promote --repo OWNER/NAME --pr N     prints {"head": <the baseline commit or null>, "note": <one line or null>}

Never refuses: every problem comes back as a note and the merge goes on without the baseline.

Where the images are: Playwright's own output. A screen state that differs from its baseline leaves
`test-results/<test-dir>/<screen>/<state>-actual.png` in the worktree of the PR's branch, the test dir's name ending in the viewport project
(baron: playwright.config.ts, tests/ui/screen.ts). A project with no docs/ui/journeys.json has no baseline, and nothing happens.

Which images: only those of the screens the diff touches (`node scripts/ui/affected-screens.mjs --json`, in the project), so an image whose
screen the diff never touched keeps its bytes. They are copied by the project's own `scripts/ui/promote-baseline.mjs --pr N --commit SHA`
(it writes docs/ui/baseline/<screen>/<state>-<viewport>.png and manifest.json), committed on the PR head in a temporary worktree and pushed
to the PR branch (a fast-forward, no force); the caller merges the new head.
"""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

PAIRS = 'test-results'
NOTHING = {'head': None, 'note': None}


def run(*command, cwd=None, timeout=300):
    try:
        return subprocess.run(command, text=True, capture_output=True, check=False, timeout=timeout, cwd=cwd)
    except (OSError, subprocess.TimeoutExpired) as failed:
        return subprocess.CompletedProcess(command, 1, '', str(failed))


def actual_images(source):
    """Every `<test-dir>/<screen>/<state>-actual.png` under `source`, as paths relative to it, sorted."""
    return sorted(i.relative_to(source) for i in source.rglob('*-actual.png') if len(i.relative_to(source).parts) == 3)


def screen_of(relative):
    """The screen id of such an image: its folder."""
    return relative.parts[1]


def source_dir(checkout, branch, given=None):
    """The folder with the after images: `given`, else test-results in the worktree of `branch` (the PR author's)."""
    if given:
        return Path(given)
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'loop' / 'scripts'))
    import after_merge

    where = after_merge.find_worktree(run('git', '-C', str(checkout), 'worktree', 'list', '--porcelain').stdout, branch)
    return Path(where) / PAIRS if where else None


def names_of(images):
    """`screen/state (test-dir)` for each image: enough to tell the viewports apart."""
    return [f'{i.parts[1]}/{i.name.removesuffix("-actual.png")} ({i.parts[0]})' for i in images]


def promote(repo, pr, branch, base, head, checkout, pairs=None):
    """{'head': the new head or None, 'note': one line or None}. Never raises."""
    try:
        return _promote(repo, pr, branch, base, head, checkout, pairs)
    except Exception as failed:  # a plain helper: whatever goes wrong is a note
        return {'head': None, 'note': f'the baseline was not promoted ({failed}); merged without it'}


def _promote(repo, pr, branch, base, head, checkout, pairs):
    if not checkout:
        return {'head': None, 'note': 'no baseline: no checkout of the repository on this machine'}
    git = lambda *args, cwd=checkout: run('git', '-C', str(cwd), *args, timeout=600)  # noqa: E731
    source = source_dir(checkout, branch, pairs)
    git('fetch', '-q', 'origin', base, branch)
    worktree = tempfile.mkdtemp(prefix='ship-baseline-')
    try:
        added = git('worktree', 'add', '-q', '--detach', worktree, head)
        if added.returncode:
            return {'head': None, 'note': f'the baseline was not promoted: no worktree of {head[:9]} ({added.stderr.strip()[-150:]})'}
        return _in_worktree(pr, branch, base, head, worktree, source, git)
    finally:
        git('worktree', 'remove', '--force', worktree)
        shutil.rmtree(worktree, ignore_errors=True)
        git('worktree', 'prune')


def _in_worktree(pr, branch, base, head, worktree, source, git):
    wt = Path(worktree)
    if not (wt / 'docs/ui/journeys.json').exists():
        return {'head': None, 'note': 'no baseline (docs/ui/journeys.json is not in this repository)'}
    images = actual_images(source) if source and source.is_dir() else []
    if not images:
        return {'head': None, 'note': f'no UI baseline change: no actual images in {source or PAIRS}'}
    touched = run('node', 'scripts/ui/affected-screens.mjs', '--json', '--base', f'origin/{base}', cwd=worktree)
    try:
        affected = set(json.loads(touched.stdout)['affected'])
    except (ValueError, KeyError):
        return {
            'head': None,
            'note': f'the baseline was not promoted: scripts/ui/affected-screens.mjs gave no answer ({touched.stderr.strip()[-150:]})',
        }
    keep = [i for i in images if screen_of(i) in affected]
    left = [names_of([i])[0] for i in images if i not in keep]
    if not keep:
        return {
            'head': None,
            'note': f'no UI baseline change: the diff touches no screen with an actual image (left alone: {", ".join(left)})',
        }
    staged = Path(tempfile.mkdtemp(prefix='ship-pairs-'))
    try:
        for image in keep:
            (staged / image).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / image, staged / image)
        done = run('node', 'scripts/ui/promote-baseline.mjs', str(staged), '--pr', str(pr), '--commit', head, cwd=worktree)
        if done.returncode:
            return {'head': None, 'note': f'the baseline was not promoted: {done.stderr.strip()[-200:]}'}
    finally:
        shutil.rmtree(staged, ignore_errors=True)
    git('add', 'docs/ui/baseline', cwd=worktree)
    if not git('status', '--porcelain', 'docs/ui/baseline', cwd=worktree).stdout.strip():
        return {'head': None, 'note': 'no UI baseline change: the actual images are already the baseline'}
    names = ', '.join(names_of(keep))
    committed = git('commit', '-q', '-m', f'Promote the reviewed UI baseline of PR #{pr}\n\n{names}', cwd=worktree)
    if committed.returncode:
        return {'head': None, 'note': f'the baseline was not promoted: git commit failed ({committed.stderr.strip()[-150:]})'}
    new = git('rev-parse', 'HEAD', cwd=worktree).stdout.strip()
    pushed = git('push', '-q', 'origin', f'{new}:refs/heads/{branch}', cwd=worktree)
    if pushed.returncode:
        return {'head': None, 'note': f'the baseline was not promoted: the push to {branch} was refused ({pushed.stderr.strip()[-150:]})'}
    extra = f'; left alone, the diff does not touch them: {", ".join(left)}' if left else ''
    return {'head': new, 'note': f'promoted the reviewed UI baseline ({names}) in {new[:9]} on {branch}{extra}'}


def pull(repo, pr):
    """(branch, base, head) of the PR, read with gh."""
    done = run('gh', 'pr', 'view', str(pr), '-R', repo, '--json', 'headRefName,baseRefName,headRefOid')
    if done.returncode:
        raise RuntimeError(f'gh could not read PR #{pr}: {(done.stderr or done.stdout).strip()[-200:]}')
    got = json.loads(done.stdout)
    return got['headRefName'], got['baseRefName'], got['headRefOid']


def main(argv=None):
    parser = argparse.ArgumentParser(description='promote the reviewed UI baseline of a PR before its merge')
    sub = parser.add_subparsers(dest='command', required=True)
    promoted = sub.add_parser('promote')
    promoted.add_argument('--repo', required=True)
    promoted.add_argument('--pr', required=True, type=int)
    promoted.add_argument('--checkout', help="the repository's main checkout on this machine (default: found beside software-factory)")
    args = parser.parse_args(argv)
    try:
        branch, base, head = pull(args.repo, args.pr)
        if args.checkout:
            checkout = Path(args.checkout)
        else:
            sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'loop' / 'scripts'))
            import after_merge

            checkout = after_merge.checkout_for(args.repo)
    except Exception as failed:  # a plain helper: whatever goes wrong is a note
        print(json.dumps({'head': None, 'note': f'the baseline was not promoted ({failed}); merged without it'}))
        return 0
    print(json.dumps(promote(args.repo, args.pr, branch, base, head, checkout)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
