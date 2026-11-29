"""The merge train's progress, one line per stage (sf#413).

Each stage of a train (libexec/local-ci `train`) or a merge (libexec/ship-merge) is one line:
  rebasing #N                      a PR's head merged onto the default branch (the train), or the base merged into it (ship merge)
  testing #N k/n <step>            the gate's k-th of n steps on that PR's head (`testing train k/n <step> (#a #b)` on the stacked head,
                                   `(bisect: #a #b)` on a prefix while the train looks for the PR that broke it)
  passed #N at <sha>               the train passed the PR's head on that commit
  merged #N at <sha>               ship merge merged it
  stopped #N: <why>                it conflicts, failed, or the merge was refused

The lines go to ${LOCAL_CI_DIR:-~/.dsh/state/local-ci}/trains/<owner>__<name>/progress.txt (appended, time-stamped) and
progress.json beside it ({repo, at, stage, pr, line, why?, sha?, lines: [the train's lines so far]}), written whole so a reader never
sees half a file. Parses on Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import os
import time
from pathlib import Path

# The lines of one train kept in progress.json; progress.txt keeps every line.
KEPT = 200


def folder(repo, env=None):
    env = os.environ if env is None else env
    root = Path(env.get('LOCAL_CI_DIR') or Path.home() / '.dsh/state/local-ci')
    return root / 'trains' / repo.replace('/', '__')


def current(repo, env=None):
    """The last stage written for `repo`, as progress.json holds it, or None."""
    try:
        return json.loads((folder(repo, env) / 'progress.json').read_text())
    except (OSError, ValueError):
        return None


class Progress:
    """One train's (or merge's) progress for `repo`. `fresh` starts progress.json's line list over (a new train)."""

    def __init__(self, repo, fresh=True, env=None):
        self.repo = repo
        self.env = os.environ if env is None else env
        self.lines = [] if fresh else list((current(repo, self.env) or {}).get('lines') or [])

    def write(self, stage, pr, line, **facts):
        at = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        place = folder(self.repo, self.env)
        try:
            place.mkdir(parents=True, exist_ok=True)
            with open(place / 'progress.txt', 'a') as out:
                out.write(f'{at} {line}\n')
            self.lines = (self.lines + [{'at': at, 'line': line}])[-KEPT:]
            status = {'repo': self.repo, 'at': at, 'stage': stage, 'pr': pr, 'line': line, **facts, 'lines': self.lines}
            tmp = place / f'progress.json.{os.getpid()}.tmp'
            tmp.write_text(json.dumps(status, indent=1))
            os.replace(tmp, place / 'progress.json')
        except OSError:
            pass  # progress is for people: a full disk must not stop a train
        return line

    def rebasing(self, pr):
        return self.write('rebasing', pr, f'rebasing #{pr}')

    def testing(self, pr, step, steps, name, prs=(), bisect=False):
        """`pr` is a PR number, or 'train' for the stacked head; `prs` are the PRs on the commit under test."""
        listed = ' '.join(f'#{n}' for n in prs)
        what = f'#{pr}' if pr != 'train' else 'train'
        tail = f' (bisect: {listed})' if bisect else f' ({listed})' if listed else ''
        return self.write('testing', pr, f'testing {what} {step}/{steps} {name}{tail}', step=step, steps=steps, name=name)

    def passed(self, pr, sha):
        return self.write('passed', pr, f'passed #{pr} at {sha[:9]}', sha=sha)

    def merged(self, pr, sha):
        return self.write('merged', pr, f'merged #{pr} at {sha[:9]}', sha=sha)

    def stopped(self, pr, why):
        return self.write('stopped', pr, f'stopped #{pr}: {why}', why=why)
