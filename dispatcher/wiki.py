"""#562: once a week a tick starts a worker that lints GOD's memory wiki (<state>/wiki, libexec/god-wiki). The dispatcher itself makes no
model call: it only starts the worker, stamps the time, and never starts a second one inside the week. No wiki yet, no worker."""
from __future__ import annotations

import time
from pathlib import Path

from . import workers

WEEK = 7 * 24 * 3600
ROOT = Path(__file__).resolve().parent.parent


def brief(wiki: Path) -> str:
    return (f'Weekly lint of GOD\'s memory wiki ({wiki}); layout and conventions in {ROOT}/god/wiki/README.md.\n'
            f'1. Run `{ROOT}/libexec/god-wiki lint --wiki {wiki} --repo {ROOT}`.\n'
            f'2. Fix what a finding names, never by deleting a claim: add the newer dated claim with `god-wiki add PAGE TEXT --supersedes eNN`; '
            f'date an undated claim only from a source you can cite (the git log, the issue), else leave it listed.\n'
            f'3. Run lint again, then send worker_done: first line says what happened, at most 5 bullets, ids and paths on a last Refs: line.\n')


def due(state: Path, now: float) -> bool:
    stamp = Path(state) / 'wiki-lint.stamp'
    try:
        return now - float(stamp.read_text()) >= WEEK
    except (OSError, ValueError):
        return True


def run(config, state: Path, now: float = None) -> bool:
    """True when a worker was started."""
    state, now = Path(state), now or time.time()
    wiki = state / 'wiki'
    if not wiki.is_dir() or not due(state, now):
        return False
    briefs = state / 'briefs'
    briefs.mkdir(parents=True, exist_ok=True)
    repo = config.home_repo
    name = f'{repo.split("/")[1]}-wiki-lint'
    file = briefs / f'{name}.md'
    file.write_text(brief(wiki))
    workers._orca(['orchestration', 'worker-start', '--spec-file', str(file), '--agent', config.agent, '--worktree', 'new-top-level',
                   '--name', name, '--repo', f'name:{repo.split("/")[1]}', '--task-title', 'Weekly lint of GOD memory wiki', '--json',
                   *(['--model', config.worker.model] + (['--effort', config.worker.effort] if config.worker.effort else []) if config.worker.model else [])])
    (state / 'wiki-lint.stamp').write_text(str(now))
    return True
