"""#562: once a week a tick starts a worker that lints GOD's memory wiki (<state>/wiki, libexec/god-wiki). The dispatcher itself makes no
model call: it only starts the worker, stamps the time, and never starts a second one inside the week. No wiki yet, no worker."""
from __future__ import annotations

import time
from pathlib import Path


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
    """Once a week, `god-wiki lint` as plain code (owner, 5 Dec 2026: lint is code, not an agent run). Its findings are said on stderr
    for the loop log and kept in <state>/wiki-lint.txt; the nightly dream and the retro fix them when they add claims. True when it ran."""
    import subprocess
    import sys
    state, now = Path(state), now or time.time()
    wiki = state / 'wiki'
    if not wiki.is_dir() or not due(state, now):
        return False
    done = subprocess.run([sys.executable, str(ROOT / 'libexec' / 'god-wiki'), 'lint', '--wiki', str(wiki), '--repo', str(ROOT)],
                          capture_output=True, text=True, check=False, timeout=300)
    (state / 'wiki-lint.txt').write_text(done.stdout + done.stderr)
    findings = [l for l in done.stdout.splitlines() if l.strip()]
    print(f'dispatch: wiki lint: {len(findings)} line(s) of findings; see {state / "wiki-lint.txt"}' if done.returncode
          else 'dispatch: wiki lint: clean', file=sys.stderr, flush=True)
    (state / 'wiki-lint.stamp').write_text(str(now))
    return True
