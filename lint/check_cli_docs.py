#!/usr/bin/env python3
"""Lint: a script's own words name only what its code reads (sf#845, folded into sf#755): every `--flag` that the module docstring or the
--help text of a bin/ or libexec/ Python script names is one of its argparse options, every repo path it names exists, and every
`bin/<script> <sub> --flag` command a worker brief or prompt in dispatcher/ quotes uses a flag that subcommand takes. On #650 the critic
found bin/critic-decide's docstring naming a --fix-of input the code could not read; docs drift from code and only a check stops it. Run
`python3 lint/check_cli_docs.py` (one line per drift, exit 1); tests/test_cli_docs.py runs it on every suite run.

Flags of other programs are skipped where the text quotes them: a `backtick` or (parenthesised) span that starts with another command
(gh, git, orca, queue.mjs, serve ...), and the few named in OTHER with the program they belong to."""

import ast
import json
import re
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAG = re.compile(r'(?<![\w-])--[a-z][a-z0-9-]*')
# the factory's own code; docs/ paths in a docstring are usually the target project's (docs/ui/journeys.json)
PATH = re.compile(r'(?<![\w./~{}-])((?:bin|libexec|dispatcher|sdlc|tests|models|review|hooks|lint|loop)/[\w.*/-]*[\w*])')
SPAN = re.compile(r'`([^`]*)`|\(([^()]*)\)')
PROGRAMS = {'gh', 'git', 'orca', 'node', 'npm', 'pnpm', 'pi', 'claude', 'codex', 'agy', 'ssh', 'curl', 'open', 'serve', 'setsid', 'nohup',
            'java', 'python3', 'pytest', 'ruff', 'tlc'}
OTHER = {'--force-with-lease': 'git push (libexec/ship-merge pushes with it)'}
# scripts whose top level reads argv by hand and hands each command to another script, which is checked on its own
BY_HAND = {'ship': 'merge is libexec/ship-merge, review-page is libexec/review-page; only `ship gate` builds a parser'}
# what the scripts are called inside other texts: bin/dispatch, {root}/bin/dispatch, ~/Workspace/software-factory/bin/critic-decide
COMMAND = re.compile(r'(?:^|[\s/}])((?:bin|libexec)/[\w.-]+)((?:\s+[a-z][\w-]*)*)')

# Run the script with argparse patched: the first parse prints every option of every (sub)parser and the help texts, and exits.
PROBE = r'''
import argparse, json, runpy, sys
def walk(p, name, opts, helps):
    opts.setdefault(name, set()).update(o for a in p._actions for o in a.option_strings)
    helps.append(p.format_help())
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            for sub, sp in a.choices.items():
                walk(sp, (name + ' ' + sub).strip(), opts, helps)
def stop(self, *a, **k):
    opts, helps = {}, []
    walk(self, '', opts, helps)
    print('@@PROBE@@' + json.dumps({'options': {k: sorted(v) for k, v in opts.items()}, 'help': '\n'.join(helps)}), flush=True)
    raise SystemExit(0)
argparse.ArgumentParser.parse_args = argparse.ArgumentParser.parse_known_args = stop
sys.argv = [sys.argv[1], '--help']
runpy.run_path(sys.argv[0], run_name='__main__')
'''


def scripts():
    """The Python scripts in bin/ and libexec/ that parse their arguments with argparse."""
    out = []
    for p in sorted([*(ROOT / 'bin').iterdir(), *(ROOT / 'libexec').iterdir()]):
        try:
            text = p.read_text()
        except (OSError, UnicodeDecodeError):
            continue
        if p.is_file() and 'python' in text.split('\n', 1)[0] + p.suffix and 'argparse' in text and p.name not in BY_HAND:
            out.append(p)
    return out


def probe(script: Path) -> dict:
    """{'options': {subcommand: [flags]}, 'help': str} of a script, from its own argparse parser."""
    with tempfile.TemporaryDirectory() as home:
        done = subprocess.run([sys.executable, '-c', PROBE, str(script)], cwd=ROOT, capture_output=True, text=True, timeout=120,
                              stdin=subprocess.DEVNULL, env={'PATH': '/usr/bin:/bin', 'HOME': home, 'PYTHONPATH': str(ROOT)})
    if '@@PROBE@@' not in done.stdout:
        raise AssertionError(f'{script.relative_to(ROOT)}: its parser could not be read\n{done.stderr[-800:]}')
    return json.loads(done.stdout.split('@@PROBE@@', 1)[1].splitlines()[0])


def others_spans(line: str, own: str):
    """The spans of a line that quote another program's command."""
    for m in SPAN.finditer(line):
        inner = (m.group(1) if m.group(1) is not None else m.group(2)).strip()
        word = inner.split(' ', 1)[0]
        first = word.rsplit('/', 1)[-1]
        if first != own and (first in PROGRAMS or first.endswith(('.mjs', '.js', '.py', '.sh')) or '/' in word):
            yield m.span()


def doc_drift(script: Path, got: dict) -> list:
    """What the script's docstring and --help name that its code does not have: a flag no parser takes, a repo path that does not exist."""
    name = script.name
    every = {o for opts in got['options'].values() for o in opts}
    doc = ast.get_docstring(ast.parse(script.read_text())) or ''
    out = []
    for line in (doc + '\n' + got['help']).splitlines():
        skip = list(others_spans(line, name))
        for m in FLAG.finditer(line):
            flag = m.group(0)
            if flag not in every and flag not in OTHER and not any(a <= m.start() < b for a, b in skip):
                out.append(f'{script.relative_to(ROOT)}: names {flag}, which it does not take: {line.strip()[:140]}')
    for line in doc.splitlines():
        for m in PATH.finditer(line):
            path = m.group(1).rstrip('.')
            if not (any(ROOT.glob(path)) if '*' in path else (ROOT / path).exists()):
                out.append(f'{script.relative_to(ROOT)}: names {path}, which does not exist: {line.strip()[:140]}')
    return sorted(set(out))


def texts(source: Path):
    """Every string the module builds (adjacent literals joined; an f-string's fields as {x})."""
    for node in ast.walk(ast.parse(source.read_text())):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value
        elif isinstance(node, ast.JoinedStr):
            yield ''.join(v.value if isinstance(v, ast.Constant) else '{x}' for v in node.values)


def brief_drift(source: Path, known: dict) -> list:
    """Commands a brief quotes in backticks, `bin/<script> <sub> ... --flag`, with a flag that (sub)command does not take."""
    out = []
    for text in texts(source):
        for span in re.findall(r'`([^`]*)`', text):
            m = COMMAND.search(span)
            if not m or Path(m.group(1)).name not in known:
                continue
            opts = known[Path(m.group(1)).name]['options']
            words = m.group(2).split()
            sub = ''
            for i in range(len(words), 0, -1):          # the longest run of words that is a subcommand
                if ' '.join(words[:i]) in opts:
                    sub = ' '.join(words[:i])
                    break
            take = set(opts.get(sub, ())) | set(opts.get('', ()))
            for flag in FLAG.findall(span[m.end():]):
                if flag not in take:
                    out.append(f'{source.relative_to(ROOT)}: `{span[:120]}` passes {flag}, which {m.group(1)}'
                               f'{" " + sub if sub else ""} does not take')
    return sorted(set(out))


def drift() -> list:
    """Every drift in this repo: the scripts' docstrings and help, then the commands dispatcher/'s briefs quote."""
    found = scripts()
    with ThreadPoolExecutor(6) as pool:
        known = {p.name: got for p, got in zip(found, pool.map(probe, found))}
    return ([line for p in found for line in doc_drift(p, known[p.name])]
            + [line for p in sorted((ROOT / 'dispatcher').glob('*.py')) for line in brief_drift(p, known)])


if __name__ == '__main__':
    lines = drift()
    print('\n'.join(lines) or 'cli docs: every flag and path named is real')
    sys.exit(1 if lines else 0)
