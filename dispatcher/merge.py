"""The merge seam: runs the merge, only after ledger.require_merge_allowed. software-factory merges with gh (its own rule); every other
repo goes through bin/ship merge. ADR 0018: a docs-only PR merges with gh."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

GH_REPOS = ('ThangVuNguyenViet/software-factory',)
SHIP = Path(__file__).resolve().parent.parent / 'bin' / 'ship'


class MergeError(Exception):
    pass


def command(repo: str, number, head: str, docs_only: bool) -> list:
    if docs_only or repo in GH_REPOS:
        return ['gh', 'pr', 'merge', str(number), '-R', repo, '--merge', '--match-head-commit', head]
    return [os.environ.get('DISPATCH_SHIP') or str(SHIP), 'merge', str(number), '--commit', head, '--repo', repo]


def run(repo: str, number, head: str, docs_only: bool):
    cmd = command(repo, number, head, docs_only)
    done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if done.returncode:
        raise MergeError(f'{" ".join(cmd)}: {(done.stderr or done.stdout).strip()[:300]}')
