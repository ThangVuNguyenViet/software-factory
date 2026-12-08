"""Joins of a conflict fix (sf#874, ADR 0045): where a PR's own change and a change main took since meet in a conflict, named with the main
PR on the other side, and whether the fix's new commits add or change a test. Read from git only, no model call.

Both readers recompute the merge with `git merge-tree --write-tree` (what `git show --remerge-diff` does inside): before_merge on the PR
head and main before the worker merges, of_merge on a merge commit's two parents after."""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from typing import List


class GitError(RuntimeError):
    """git could not read what was asked (no checkout, a commit missing): the caller notes it and never refuses on it."""


@dataclass(frozen=True)
class Join:
    path: str                 # the conflicted file
    where: str                # the enclosing class or function of the conflicted hunk ('Task', 'Task.brief'); '' at the top level
    main_side: str            # the main commit on the other side: 'PR #719 (#702)' for a PR's merge, else the short sha and subject

    def line(self) -> str:
        return f'{self.path}{f" ({self.where})" if self.where else ""} with {self.main_side}'


DEF = re.compile(r'^(\s*)(?:export\s+)?(?:default\s+)?(?:async\s+)?(?:def|class|function|func|fn|interface|struct|impl|module)\s+([\w$.]+)')


def _git(repo_dir: str, *args: str, ok=(0,)) -> str:
    env = {k: v for k, v in os.environ.items() if k not in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE')}
    try:
        done = subprocess.run(['git', '-C', repo_dir, *args], capture_output=True, text=True, timeout=120, env=env)
    except (OSError, subprocess.TimeoutExpired) as err:
        raise GitError(str(err)) from err
    if done.returncode not in ok:
        raise GitError(f'git {" ".join(args[:2])}: {(done.stderr or done.stdout).strip()[:200]}')
    return done.stdout


def _where(text: str) -> List[str]:
    """The enclosing class or function of each conflict block in a file with conflict markers, outermost first ('Task.brief')."""
    lines = text.splitlines()
    out = []
    for i, line in enumerate(lines):
        if not line.startswith('<<<<<<<'):
            continue
        body = next((l for l in lines[i + 1:] if l.strip() and not l.startswith(('=======', '>>>>>>>', '|||||||'))), '')
        indent = len(body) - len(body.lstrip())
        names = []
        for above in reversed(lines[:i]):
            m = DEF.match(above)
            if m and len(m.group(1)) < indent:
                names.insert(0, m.group(2))
                indent = len(m.group(1))
                if indent == 0:
                    break
        name = '.'.join(names)
        if name not in out:
            out.append(name)
    return out


def _main_side(repo_dir: str, base: str, main_ref: str, path: str) -> str:
    """The latest commit on main's first-parent line since `base` that touched `path`, named by its PR when it is a PR's merge."""
    row = _git(repo_dir, 'log', '--first-parent', '-1', '--format=%h%x00%s', f'{base}..{main_ref}', '--', path).strip()
    if not row:
        return f'main ({main_ref})'
    sha, _, subject = row.partition('\0')
    m = re.match(r'Merge pull request #(\d+) from (\S+)', subject)
    if m:
        issue = re.search(r'-(\d+)-[a-z]+$', m.group(2))
        return f'PR #{m.group(1)}' + (f' (#{issue.group(1)})' if issue else '')
    m = re.search(r'\(#(\d+)\)$', subject)
    return f'PR #{m.group(1)}' if m else f'{sha} {subject[:60]}'


def _conflicted(repo_dir: str, ours: str, theirs: str):
    """(the tree git's merge of the two writes, with conflict markers; the conflicted paths)."""
    out = _git(repo_dir, 'merge-tree', '--write-tree', '--name-only', '--no-messages', ours, theirs, ok=(0, 1))
    tree, *paths = out.split('\n')
    return tree.strip(), [p for p in dict.fromkeys(paths) if p]


def before_merge(repo_dir: str, head: str, main_ref: str) -> List[Join]:
    """The joins merging `main_ref` into `head` would make; [] when it merges clean. Raises GitError when git cannot read them."""
    tree, paths = _conflicted(repo_dir, head, main_ref)
    if not paths:
        return []
    base = _git(repo_dir, 'merge-base', head, main_ref).strip()
    found = []
    for path in paths:
        side = _main_side(repo_dir, base, main_ref, path)
        try:
            places = _where(_git(repo_dir, 'show', f'{tree}:{path}'))
        except GitError:            # deleted on one side, or a binary file: the file is the join
            places = []
        found += [Join(path, where, side) for where in places or ['']]
    return found


def main_in(repo_dir: str, base: str, pr) -> str:
    """Fetch main and the PR's head into a checkout of the repo (best effort: a failed fetch reads what is there); main's ref there."""
    if pr:
        try:
            _git(repo_dir, 'fetch', '-q', 'origin', base, f'pull/{pr}/head')
        except GitError:
            pass
    for ref in (f'origin/{base}', base):
        try:
            _git(repo_dir, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}')
            return ref
        except GitError:
            continue
    raise GitError(f'no {base} in {repo_dir}')


def of_merge(repo_dir: str, merge_sha: str) -> List[Join]:
    """The joins a merge commit resolved (its own branch is the first parent, main the second); [] for a merge with no conflict."""
    parents = _git(repo_dir, 'rev-list', '--parents', '-n', '1', merge_sha).split()[1:]
    return before_merge(repo_dir, parents[0], parents[1]) if len(parents) == 2 else []


# owner, 8 Dec 2026, spec round (kept): conflicts only in lockfiles, generated files, migration snapshots and journals, and docs are no joins
NOT_CODE = re.compile(
    r'(^|/)(package-lock\.json|npm-shrinkwrap\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb?|go\.sum|[^/]*\.lock)$'      # lockfiles
    r'|\.(g|freezed|mapper|gr|config)\.dart$|_pb2(_grpc)?\.pyi?$|\.pb\.go$|\.min\.(js|css)$|\.snap$'                     # generated
    r'|(^|/)(__generated__|generated)/'
    r'|(^|/)meta/(_journal|\d+_snapshot)\.json$|(^|/)migrations?/.*snapshot[^/]*\.json$'                                  # migration journals
    r'|\.md$|^(docs|plans)/', re.I)                                                                                   # docs


def is_code(path: str) -> bool:
    return not NOT_CODE.search(path)


TEST_FILE = re.compile(r'(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.[^/]+$|\.test\.[^/]+$|[._]spec\.[^/]+$')


def is_test(path: str) -> bool:
    return bool(TEST_FILE.search(path))


def tests_changed(repo_dir: str, old_head: str, new_head: str) -> List[str]:
    """Test files the fix itself added or changed: its own commits in old_head..new_head (the first-parent line, so main's commits a merge
    brings in never count) and each merge's own resolution (its remerge-diff), less the files that merge resolved from a conflict: taking
    a side of a conflicted test is no joint test (critic, PR #891)."""
    found = []
    for row in _git(repo_dir, 'rev-list', '--first-parent', '--parents', f'{old_head}..{new_head}').splitlines():
        sha, *parents = row.split()
        if len(parents) > 1:
            names = _git(repo_dir, 'show', '--remerge-diff', '--format=', '--name-only', '--diff-filter=d', sha).splitlines()
            conflicted = set(_conflicted(repo_dir, parents[0], parents[1])[1])
            names = [n for n in names if n not in conflicted]
        else:
            names = _git(repo_dir, 'diff-tree', '-r', '--root', '--no-commit-id', '--name-only', '--diff-filter=d', sha).splitlines()
        found += [n for n in names if n and is_test(n)]
    return list(dict.fromkeys(found))


def _code(found: List[Join]) -> List[Join]:
    return [j for j in found if is_code(j.path) and not is_test(j.path)]


def untested(repo_dir: str, old_head: str, new_head: str, main_ref: str = 'origin/main') -> List[Join]:
    """The code joins a fix made when its new commits add or change no test; else []. A fix by merge: the merges on its own line
    (old_head..new_head). A fix by rebase (old_head is no ancestor of new_head; critic, PR #891): the joins of old_head with the main it
    was replayed on, and the tests that differ between that merge made by git and the new head."""
    rebased = subprocess.run(['git', '-C', repo_dir, 'merge-base', '--is-ancestor', old_head, new_head], capture_output=True).returncode == 1
    if not rebased:
        merges = _git(repo_dir, 'rev-list', '--first-parent', '--merges', f'{old_head}..{new_head}').split()
        found = _code([j for m in merges for j in of_merge(repo_dir, m)])
        return found if found and not tests_changed(repo_dir, old_head, new_head) else []
    ref = main_ref
    if subprocess.run(['git', '-C', repo_dir, 'rev-parse', '--verify', '-q', f'{ref}^{{commit}}'], capture_output=True).returncode:
        ref = main_ref.removeprefix('origin/')         # a checkout with no remote: the local branch
    onto = _git(repo_dir, 'merge-base', new_head, ref).strip()
    found = _code(before_merge(repo_dir, old_head, onto))
    if not found:
        return []
    tree, conflicted = _conflicted(repo_dir, old_head, onto)
    names = _git(repo_dir, 'diff', '--name-only', '--diff-filter=d', tree, new_head).splitlines()
    return [] if any(is_test(n) and n not in conflicted for n in names) else found
