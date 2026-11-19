"""What the ticket run's scripts share: the run's worktree, software-factory's `bin/ship`, git, and the one JSON object in and out."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

WORKDIR = Path(os.environ.get('AIP_WORKDIR') or os.getcwd())
# This script's pinned software-factory tree (<pin>/procedures/ticket/scripts): its review/ files are read from here.
PIN = Path(__file__).resolve().parents[3]


def state():
    return json.load(sys.stdin)['state']


def answer(**outputs):
    json.dump(outputs, sys.stdout)


def run(*argv, check=True, env=None):
    done = subprocess.run(list(argv), cwd=WORKDIR, check=False, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if check and done.returncode != 0:
        sys.exit(f'{" ".join(argv[:3])} exited with {done.returncode}:\n{(done.stdout + done.stderr).strip()[-3000:]}')
    return done


def ship(*args, check=True):
    """software-factory's bin/ship from the checkout the run was started from (it carries the installed node packages the page needs),
    run in place: a step is already detached from every session."""
    factory = Path(os.environ.get('SOFTWARE_FACTORY') or PIN)
    return run(sys.executable, str(factory / 'bin' / 'ship'), *args, check=check, env={'SHIP_DETACH': '0'})


def git(*args):
    return run('git', *args, check=False).stdout.strip()


def base():
    """origin's default branch (origin/HEAD, else origin/main), else the local main."""
    named = git('symbolic-ref', '--short', 'refs/remotes/origin/HEAD')
    if named:
        return named
    return 'origin/main' if git('rev-parse', '--verify', '-q', 'origin/main') else 'main'


def ticket_key(ticket):
    """OWNER/REPO#N from the issue's url."""
    found = re.search(r'github\.com/([\w.-]+/[\w.-]+)/issues/(\d+)', ticket.get('url') or '')
    if not found:
        sys.exit(f'the ticket has no GitHub issue url: {ticket.get("url")!r}')
    return f'{found.group(1)}#{found.group(2)}'
