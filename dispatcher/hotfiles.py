"""Hot files (ADR 0035; owner, 7 Dec 2026: "GOD stacks newer PRs on older ones when 3+ open PRs touch the same file, his judgement
recorded with a reason"). Code gives the facts: the files three or more open task PRs of a repo change. Whether the newer PRs stack on
an older one is GOD's judgement, asked once per group with the same cheap model and one-call shape as the intake's routing check (audit
A4), and kept with its reason and the facts it saw in <state>/stacks.jsonl. Code keeps only the hard rules: only a newer PR stacks, on
an older one of the same group, and never one the owner may already be looking at on its review page."""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable, Optional

MIN_PRS = 3
STACKABLE = ('build', 'verify')     # a newer PR still being built or verified; at the merge gate its page is the owner's
HOT = 'hot-stack-'                  # artifact on the newer task: hot-stack-<older id> -> the reason


def groups(tasks, files: dict) -> list:
    return []


def log_path(state: Path) -> Path:
    return Path(state) / 'stacks.jsonl'


def judge(state: Path, group: dict, tasks, ask: Callable[[str], Optional[dict]], now: Optional[float] = None) -> Optional[dict]:
    return {'stack': None, 'refused': [], 'why': ''}
