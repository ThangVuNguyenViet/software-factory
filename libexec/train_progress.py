"""The merge train's progress, one line per stage (sf#413), for the person, the orchestrator and the queue keeper.

Each stage of a train (libexec/local-ci `train`) or a merge (libexec/ship-merge) is one line:
  rebasing #N                      a PR's head merged onto the default branch (the train), or the base merged into it (ship merge)
  testing #N k/n <step>            the gate's k-th of n steps on that PR's head (`testing train k/n <step> (#a #b)` on the stacked head,
                                   `(bisect: #a #b)` on a prefix while the train looks for the PR that broke it)
  passed #N at <sha>               the train passed the PR's head on that commit
  merged #N at <sha>               ship merge merged it
  stopped #N: <why>                it conflicts, failed, or the merge was refused

The lines go to ${LOCAL_CI_DIR:-~/.dsh/state/local-ci}/trains/<owner>__<name>/progress.txt (appended, time-stamped) and
progress.json beside it ({repo, at, stage, pr, line, why?, sha?, lines: [the train's lines so far]}), written whole so a reader never
sees half a file. The same line is the Session's progress note: `runpane sessions update` sets its nextAction to
"Merge train <repo>: <line>", which neither clears what the orchestrator waits on (no `runpane report`) nor raises a card (no
`runpane notify`). The Session is LOCAL_CI_SESSION, else the caller's (PANE_ORCHESTRATION_SESSION_ID or a PANE_SESSION_DIR named
__orchestration_session_*); with none, or no runpane, only the files are written. Parses on Python 3.9 (macOS's /usr/bin/python3).
"""

import json
import os
import subprocess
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


def session(env=None):
    env = os.environ if env is None else env
    if 'LOCAL_CI_SESSION' in env:
        return env['LOCAL_CI_SESSION'].strip() or None
    found = env.get('PANE_ORCHESTRATION_SESSION_ID') or ''
    if not found and env.get('PANE_SESSION_DIR'):
        name = Path(env['PANE_SESSION_DIR']).name
        found = name if name.startswith('__orchestration_session_') else ''
    return found.strip() or None


def note(repo, line, env=None):
    """The line as the Session's progress note. True when Pane took it; never raises."""
    env = os.environ if env is None else env
    target = session(env)
    if not target:
        return False
    runpane = env.get('PANE_RUNPANE_BIN') or 'runpane'
    payload = json.dumps({'nextAction': f'Merge train {repo}: {line}'})
    try:
        done = subprocess.run([runpane, 'sessions', 'update', '--session', target, '--from-json', '-', '--json'], input=payload,
                              capture_output=True, text=True, timeout=20, check=False)  # fmt: skip
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0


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
        note(self.repo, line, self.env)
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
