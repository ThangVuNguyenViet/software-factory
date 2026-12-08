"""Scope bleed (sf#873, ADR 0044): a PR whose diff against its base shows files outside its own change.

A stacked PR takes main only through its base. When its branch merges main itself while the base lags main (#688: base #663, WORKFLOW
step 8's `git merge origin/main`), main's commits show in its diff against the base, and the owner and the critic cannot see the real
change. Two git facts find it, read in a checkout of the PR's repository:

  own change   the files the PR's own commits touch (non-merge commits on neither the base nor main); any other file in the diff against
               the base is bleed;
  foreign      a merge of another open PR's branch (not the base): that PR's work rides in this one.

Used by `bin/dispatch worker-done` (refuses), `libexec/sdlc-check --gate merge` and `bin/critic-decide` (warn). Never blocks a merge.
"""
from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass, field
from typing import Optional


@dataclass(frozen=True)
class Bleed:
    files: list = field(default_factory=list)     # in the PR's diff against its base, touched by none of its own commits
    foreign: list = field(default_factory=list)   # open PR branches (other than the base) merged in, e.g. "PR #680 (branch x)"
    behind: int = 0                               # commits main has that the base lacks
    base: str = ''
    main: str = 'main'
    own_lines: int = 0                            # lines the own change adds and deletes (critic-decide sizes from it)

    def __bool__(self):
        return bool(self.files or self.foreign)

    def message(self) -> str:
        """What is wrong, why, and the fix, for the implementor (worker-done) and the critic (critic-decide)."""
        out = []
        if self.files:
            shown = ', '.join(self.files[:12]) + (f' and {len(self.files) - 12} more' if len(self.files) > 12 else '')
            out.append(f'the PR\'s diff against its base `{self.base}` shows {len(self.files)} file(s) none of its own commits touch: {shown}.')
            if self.base != self.main and self.behind:
                out.append(f'The base is {self.behind} commit(s) behind {self.main} and the branch took {self.main}\'s commits itself. A stacked '
                           f'branch never merges origin/{self.main} while its base is open: the dispatcher updates the base with {self.main}, '
                           f'then you merge origin/{self.base} and the diff shows only your change. Rebuild the branch from origin/{self.base} '
                           'with your own commits (cherry-pick them onto a new branch and push it in place of this one).')
            else:
                out.append(f'Merge origin/{self.base} into your branch so the diff shows only your change.')
        if self.foreign:
            out.append(f'It merged another task\'s open PR branch: {", ".join(self.foreign)}. Never merge another task\'s branch into yours; '
                       'stack on it instead (its PR becomes your base), or wait for it to reach main.')
        return ' '.join(out)


def _git(repo_dir: str, *args: str, ok=False) -> Optional[str]:
    done = subprocess.run(['git', '-C', str(repo_dir), *args], capture_output=True, text=True, check=False)
    if done.returncode:
        if ok:
            return None
        raise RuntimeError(f'git {" ".join(args)}: {done.stderr.strip()[:200]}')
    return done.stdout.strip()


def _gh(*args: str) -> str:
    import os
    done = subprocess.run([os.environ.get('GH_CLI_COMMAND', 'gh'), *args], capture_output=True, text=True, check=False)
    if done.returncode:
        raise RuntimeError(f'gh {" ".join(args[:3])}: {(done.stderr or done.stdout).strip()[:200]}')
    return done.stdout


def own_commits(repo_dir: str, head: str, base_ref: str, main_ref: str) -> list:
    """The PR's own commits: on its head, on neither its base nor main, merges left out."""
    refs = [head, f'^{base_ref}'] + ([f'^{main_ref}'] if main_ref != base_ref else [])
    return (_git(repo_dir, 'rev-list', '--no-merges', *refs) or '').split()


def _touched(repo_dir: str, commits: list) -> set:
    files = set()
    for c in commits:
        files.update(f for f in (_git(repo_dir, 'diff-tree', '--no-commit-id', '--name-only', '-r', '--root', c) or '').splitlines() if f)
    return files


def _ancestor(repo_dir: str, a: str, b: str) -> bool:
    return subprocess.run(['git', '-C', str(repo_dir), 'merge-base', '--is-ancestor', a, b], capture_output=True, check=False).returncode == 0


def _foreign(repo_dir: str, head: str, base_ref: str, main_ref: str, others: list) -> list:
    """Open PRs (not the base, not this PR) whose branch a merge commit of the PR brought in: its merged parent is that PR's head or an
    ancestor of it, or its message names the branch or the PR."""
    refs = [head, f'^{base_ref}'] + ([f'^{main_ref}'] if main_ref != base_ref else [])
    out = []
    for line in (_git(repo_dir, 'rev-list', '--merges', '--format=%P%n%s', *refs) or '').split('commit ')[1:]:
        parts = line.splitlines()
        parents, subject = (parts[1].split() if len(parts) > 1 else []), (parts[2] if len(parts) > 2 else '')
        for p in parents[1:]:
            if _ancestor(repo_dir, p, main_ref) or _ancestor(repo_dir, p, base_ref):
                continue        # main's or the base's own commits (merging main is the files check's business), never another PR's
            for pr in others:
                oid, branch, n = pr.get('headRefOid') or '', pr.get('headRefName') or '', pr.get('number')
                named = bool(re.search(rf"(?:'|/|\s){re.escape(branch)}(?:'|\s|$)", subject)) or f'#{n} ' in f'{subject} '
                known = bool(oid) and _git(repo_dir, 'cat-file', '-e', f'{oid}^{{commit}}', ok=True) is not None
                if p == oid or (known and _ancestor(repo_dir, p, oid)) or (named and not known):
                    label = f'PR #{n} (branch {branch})'
                    if label not in out:
                        out.append(label)
    return out


def check(repo_dir: str, repo: str, pr, gh=None, default_branch: str = 'main') -> Optional[Bleed]:
    """The PR's bleed, read from GitHub (its base and head, the open PR list) and git in `repo_dir`, a checkout of `repo`.
    None when it cannot be read here (the checkout is of another repository, the head is not fetched)."""
    if gh is None:
        gh = _gh
    url = (_git(repo_dir, 'remote', 'get-url', 'origin', ok=True) or '').lower()
    slug = re.search(r'[:/]([^/:]+/[^/]+?)(?:\.git)?/?$', url)
    if not slug or slug.group(1) != repo.lower():
        return None
    info = json.loads(gh('pr', 'view', str(pr), '-R', repo, '--json', 'baseRefName,headRefName,headRefOid') or '{}')
    base, branch, head = info.get('baseRefName') or default_branch, info.get('headRefName'), info.get('headRefOid')
    if _git(repo_dir, 'fetch', '-q', 'origin', *dict.fromkeys(b for b in (base, default_branch) if b), ok=True) is None:
        return None             # stale refs would give a false answer: the check did not run
    if branch:
        _git(repo_dir, 'fetch', '-q', 'origin', branch, ok=True)     # the head may already be here (the worker's own checkout)
    if not head or _git(repo_dir, 'cat-file', '-e', f'{head}^{{commit}}', ok=True) is None:
        return None
    base_ref, main_ref = f'origin/{base}', f'origin/{default_branch}'
    mine = own_commits(repo_dir, head, base_ref, main_ref)
    own = _touched(repo_dir, mine)
    shown = [f for f in (_git(repo_dir, 'diff', '--name-only', f'{base_ref}...{head}') or '').splitlines() if f]
    files = sorted(f for f in shown if f not in own)
    behind = int(_git(repo_dir, 'rev-list', '--count', f'{base_ref}..{main_ref}') or 0) if base != default_branch else 0
    others = [p for p in json.loads(gh('pr', 'list', '-R', repo, '--state', 'open', '--json', 'number,headRefName,headRefOid',
                                       '--limit', '200') or '[]')
              if str(p.get('number')) != str(pr) and p.get('headRefName') not in (base, default_branch)]
    foreign = _foreign(repo_dir, head, base_ref, main_ref, others)
    lines = 0
    for c in mine:
        for row in (_git(repo_dir, 'show', '--numstat', '--format=', c) or '').splitlines():
            a, d = (row.split('\t') + ['', ''])[:2]
            lines += (int(a) if a.isdigit() else 0) + (int(d) if d.isdigit() else 0)
    return Bleed(files, foreign, behind, base, default_branch, lines)
