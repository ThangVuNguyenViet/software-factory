#!/usr/bin/env python3
"""Runs every tests/test_*.py, one process per file, in parallel, each with its own timeout (sf#614).

`python3 -m unittest discover -s tests` is one process: one test that waits stalls the whole run and names nothing.
Here a file that passes its timeout is killed and named, the slowest files are listed, and the exit code is 1 on any failure.

    python3 tests/run_all.py [--jobs N] [--timeout SECONDS] [name-substring ...]

Every file runs under one interpreter that can import plistlib (Homebrew's Pythons on this Mac cannot load pyexpat or have no PyYAML; Apple's /usr/bin/python3 has both);
a `python3` on PATH for the children points at it, so the scripts in bin/ use it too.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = [sys.executable, 'python3', 'python3.13', 'python3.12', 'python3.11', 'python3.10', '/usr/bin/python3']


# sf#768: a git hook exports GIT_DIR (and friends); a test's `git config` or `git init` in its temp repo then writes to the real repo
# (21 Nov: the old ship-merge test wrote user.name t, user.email t@t into the shared checkout's config). No test file inherits them.
GIT_LOCATION = (
    'GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY', 'GIT_PREFIX', 'GIT_NAMESPACE',
    'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CEILING_DIRECTORIES', 'GIT_CONFIG', 'GIT_CONFIG_PARAMETERS', 'GIT_CONFIG_COUNT',
)


PROBE = 'import sys, plistlib, xml.parsers.expat, unittest; assert sys.version_info >= (3, 11)'


def works(name, extra=''):
    return subprocess.run([name, '-c', PROBE + extra], capture_output=True, check=False).returncode == 0


def working_python():
    """The first Python 3.11+ that has plistlib and PyYAML; else a venv of the first without PyYAML, with PyYAML installed once."""
    found = list(filter(None, (shutil.which(c) for c in CANDIDATES)))
    for name in found:
        if works(name, '; import yaml'):
            return subprocess.run(
                [name, '-c', 'import sys; print(sys.executable)'], capture_output=True, text=True, check=True
            ).stdout.strip()
    for name in found:
        if works(name):
            venv = Path.home() / '.cache' / 'sf-tests-venv'
            if not (venv / 'bin' / 'python').exists():
                subprocess.run([name, '-m', 'venv', str(venv)], check=True)
                subprocess.run([str(venv / 'bin' / 'python'), '-m', 'pip', 'install', '-q', 'pyyaml'], check=True)
            return str(venv / 'bin' / 'python')
    sys.exit('run_all: no Python 3.11+ here can import plistlib')


def run_file(python, path, timeout, env):
    started = time.time()
    try:
        done = subprocess.run(
            [python, '-m', 'unittest', f'tests.{path.stem}'],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        status, output = ('ok' if done.returncode == 0 else 'FAIL'), done.stdout + done.stderr
    except subprocess.TimeoutExpired as stopped:
        partial = (stopped.stdout or b'') + (stopped.stderr or b'')
        status, output = 'TIMEOUT', partial.decode() if isinstance(partial, bytes) else partial
    return path.stem, status, round(time.time() - started), output


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--jobs', type=int, default=min(8, os.cpu_count() or 2))
    parser.add_argument('--timeout', type=int, default=300, help='seconds one test file may run')
    parser.add_argument('names', nargs='*', help='run only the files whose name holds one of these')
    args = parser.parse_args(argv)
    python = working_python()
    shim = tempfile.mkdtemp(prefix='run-all-python-')
    os.symlink(python, os.path.join(shim, 'python3'))
    env = {**{k: v for k, v in os.environ.items() if k not in GIT_LOCATION}, 'PATH': f'{shim}{os.pathsep}{os.environ["PATH"]}', 'PYTHONDONTWRITEBYTECODE': '1'}
    files = [p for p in sorted((ROOT / 'tests').glob('test_*.py')) if not args.names or any(n in p.stem for n in args.names)]
    started = time.time()
    with ThreadPoolExecutor(args.jobs) as pool:
        results = list(pool.map(lambda p: run_file(python, p, args.timeout, env), files))
    bad = [r for r in results if r[1] != 'ok']
    for name, status, seconds, output in bad:
        print(f'\n===== {status}: {name} ({seconds}s) =====\n{output[-3000:]}')
    print(f'\n{len(files)} files with {python}, {len(bad)} not ok, {round(time.time() - started)}s')
    print('slowest:', ', '.join(f'{n} {s}s' for n, _, s, _ in sorted(results, key=lambda r: -r[2])[:5]))
    for name, status, _, _ in bad:
        print(f'  {status} {name}')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
