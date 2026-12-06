"""Mutation on the changed lines (owner, 6 Dec 2026): advisory facts for the critic, never a block.

StrykerJS (`--incremental`, `--mutate` limited to the changed lines) for TS/JS, mutmut for Python; Dart gets no mutation run (the red check
alone). A tool that is not installed in the repo is skipped with one line and never installed into a product repo. A surviving mutant on a
changed line and a new test that kills no mutant are flags: the critic judges each one, because equivalent mutants are noisy."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

from . import redcheck, testrules

JS = ('.ts', '.tsx', '.js', '.mjs', '.cjs', '.jsx')


def parse_stryker(report: dict, changed: dict, new_tests: list) -> dict:
    """Survivors on the changed lines, and the new tests no mutant was killed by (Stryker records the killing test ids)."""
    survivors, killers, killed = [], set(), 0
    for path, data in (report.get('files') or {}).items():
        for m in data.get('mutants', []):
            line = (m.get('location') or {}).get('start', {}).get('line')
            if m.get('status') == 'Killed':
                killed += 1
                killers.update(m.get('killedBy') or [])
            elif m.get('status') == 'Survived' and line in changed.get(path, set()):
                survivors.append({'file': path, 'line': line, 'mutator': m.get('mutatorName', '')})
    names = {t['id']: t['name'] for f in (report.get('testFiles') or {}).values() for t in f.get('tests', [])}
    flags = [{'test': n, 'why': 'kills no mutant on the changed lines'} for n in new_tests
             if n in names.values() and not any(names.get(k) == n for k in killers)]
    return {'survivors': survivors, 'flags': flags, 'killed': killed}


def parse_mutmut(results: str) -> dict:
    """`mutmut results`: the Survived count; mutmut reports no killers per test, so only a run with no kill flags the new tests."""
    survived = re.search(r'Survived\s+\S+\s+\((\d+)\)', results)
    return {'survived': int(survived.group(1)) if survived else 0, 'killed': 0 if survived else 1}


def changed_lines(repo, base, head):
    """{path: {lines}} for the non-test source files the PR changes, and the names of the test files."""
    src, tests = {}, []
    for path in testrules.sh(repo, 'diff', '--name-only', '--diff-filter=AM', f'{base}..{head}').split():
        if not testrules.SOURCE_FILE.search(path):
            continue
        if testrules.TEST_FILE.search(path):
            tests.append(path)
        else:
            src[path] = testrules.added_lines(repo, base, head, path)
    return src, tests


def run(repo_dir: str, base: str, head: str, run=redcheck.sh) -> dict:
    src, tests = changed_lines(repo_dir, base, head)
    root = Path(repo_dir)
    out = {'status': 'skipped', 'note': 'mutation: no source file changed', 'survivors': [], 'flags': [], 'killed': 0}
    notes = []
    py = [p for p in src if p.endswith('.py')]
    js = [p for p in src if p.endswith(JS)]
    dart = [p for p in src if p.endswith('.dart')]
    if dart:
        notes.append('mutation: no run for Dart, the red check alone')
    if js:
        if not (root / 'node_modules' / '.bin' / 'stryker').exists():
            notes.append('mutation: skipped for TS/JS, StrykerJS is not installed in this repo')
        else:
            spans = ','.join(f'{p}:{min(l)}-{max(l)}' for p, l in src.items() if p in js and l)
            code, _ = run(['npx', 'stryker', 'run', '--incremental', '--mutate', spans], repo_dir)
            report = root / 'reports' / 'mutation' / 'mutation.json'
            if code and not report.is_file():
                notes.append(f'mutation: StrykerJS failed (exit {code}), no result')
            else:
                names = re.findall(r"""(?:it|test)\(\s*['"`](.+?)['"`]""", '\n'.join(testrules.sh(repo_dir, 'show', f'{head}:{t}') for t in tests))
                got = parse_stryker(json.loads(report.read_text()), {p: l for p, l in src.items() if p in js}, names)
                out.update(status='ran', note='mutation: StrykerJS ran on the changed lines', **got)
    if py:
        code, text = run([sys.executable, '-m', 'mutmut', '--version'], repo_dir)
        if code:
            notes.append('mutation: skipped for Python, mutmut is not installed in this repo')
        else:
            run([sys.executable, '-m', 'mutmut', 'run', '--paths-to-mutate', ','.join(py)], repo_dir)
            _, text = run([sys.executable, '-m', 'mutmut', 'results'], repo_dir)
            got = parse_mutmut(text)
            out.update(status='ran', note='mutation: mutmut ran on the changed files', killed=out['killed'] + got['killed'])
            if got['survived']:
                out['survivors'] += [{'file': ','.join(py), 'line': 0, 'mutator': f'{got["survived"]} survived'}]
    if out['status'] == 'skipped' and notes:
        out['note'] = notes[0] if len(notes) == 1 else ' | '.join(notes)
    elif notes:
        out['note'] += ' | ' + ' | '.join(notes)
    return out
