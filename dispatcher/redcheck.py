"""Red evidence from git (owner, 6 Dec 2026): a hard fact check, no model call.

The PR body names, per slice, a test and its failing output (a "Red" section). For each named test this finds the commit of the PR that
added it, runs it there (the implementation is a later commit) and at the head. It must fail at its own commit for the behaviour, not for a
missing import or symbol, and pass at the head. Files the tdd skill exempts (prompt text, UI copy, config values, styling, layout) are
declared "No test: <exception>" in the body; the check accepts the declaration and the critic judges it."""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

# a red that is only a missing module, name or attribute says nothing about the behaviour (tdd skill: "fail on the behaviour, not on a missing symbol")
WRONG_REASON = re.compile(r'ImportError|ModuleNotFoundError|NameError|Cannot find module|ERR_MODULE_NOT_FOUND|is not defined|SyntaxError|'
                          r"module '[^']*' has no attribute|Could not find|Undefined name|no tests ran|Ran 0 tests|No tests found|Failed to load", re.I)
FAILING_LINE = re.compile(r'AssertionError|AssertError|Error|FAIL|not ok|expected|Expected', re.I)


@dataclass
class Result:
    problems: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    slices: list = field(default_factory=list)
    no_test: list = field(default_factory=list)
    evidence: list = field(default_factory=list)     # (kind, text): kind 'verification' (b) or 'formal' (c)

    @property
    def ok(self) -> bool:
        return not self.problems


def parse_body(body: str) -> Result:
    """The Red section's slices (each backticked `file::name`, with the text after it as its output) and every "No test: <why>" line."""
    out = Result()
    in_red = False
    for line in (body or '').splitlines():
        heading = re.match(r'#+\s*(.*)', line)
        if heading:
            in_red = heading.group(1).strip().lower().startswith('red')
            continue
        declared = re.match(r'\s*(?:[-*]\s*)?No test:\s*(.+)', line, re.I)
        if declared:
            out.no_test.append(declared.group(1).strip())
            continue
        kind = re.match(r'\s*(?:[-*]\s*)?(Verification run|Formal check):\s*(\S.*)', line, re.I)
        if kind:
            out.evidence.append(('verification' if kind.group(1).lower().startswith('verif') else 'formal', kind.group(2).strip()))
            continue
        if not in_red:
            continue
        named = re.search(r'`([^`\s][^`]*::[^`]+)`', line)
        if named:
            out.slices.append({'test': named.group(1).strip(), 'output': line[named.end():].lstrip(' :-').strip()})
        elif out.slices and line.strip():
            out.slices[-1]['output'] = (out.slices[-1]['output'] + '\n' + line.strip()).strip()
    return out


def sh(argv, cwd, timeout=300) -> tuple:
    try:
        done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired) as err:
        return 124, f'{argv[0]} could not run: {err}'
    return done.returncode, done.stdout + done.stderr


def split_test(test: str) -> tuple:
    file, _, name = test.partition('::')
    return file, name


def runner_for(root: Path, test: str) -> Optional[list]:
    """The command that runs one test, read from the repo the way its own tests run; None when no runner can be determined."""
    file, name = split_test(test)
    path = root / file
    leaf = name.split('::')[-1]
    if file.endswith('.py'):
        text = path.read_text(errors='replace') if path.is_file() else ''
        if re.search(r'^\s*(import pytest|from pytest)', text, re.M):
            return [sys.executable, '-m', 'pytest', '-x', '-q', f'{file}::{name}']
        dotted = '.'.join([file[:-3].replace('/', '.'), *name.split('::')])
        return [sys.executable, '-m', 'unittest', dotted]
    if file.endswith(('.mjs', '.js', '.ts', '.tsx', '.cjs')):
        pkg = root / 'package.json'
        if pkg.is_file() and 'vitest' in pkg.read_text(errors='replace'):
            return ['npx', 'vitest', 'run', file, '-t', leaf]
        return ['node', '--test', f'--test-name-pattern={re.escape(leaf)}', file]
    if file.endswith('_test.dart'):
        pubspec = root / 'pubspec.yaml'
        flutter = pubspec.is_file() and 'sdk: flutter' in pubspec.read_text(errors='replace')
        return ['flutter' if flutter else 'dart', 'test', file, '--plain-name', leaf]
    return None


def materialize(repo: str, sha: str, into: Path) -> Path:
    """The tree at `sha` in a temp folder (git archive: no worktree is created); node_modules and virtualenvs are linked in."""
    packed = subprocess.run(['git', '-C', repo, 'archive', sha], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-f', '-', '-C', str(into)], input=packed, check=True)
    for name in ('node_modules', '.venv', '.dart_tool'):
        if (Path(repo) / name).exists() and not (into / name).exists():
            (into / name).symlink_to(Path(repo) / name)
    return into


def adding_commit(repo: str, base: str, head: str, file: str, name: str) -> Optional[str]:
    """The first commit of base..head that brings the test's name into its file (git pickaxe)."""
    leaf = name.split('::')[-1]
    done = subprocess.run(['git', '-C', repo, 'log', '--reverse', '--format=%H', f'-S{leaf}', f'{base}..{head}', '--', file],
                          capture_output=True, text=True, check=False)
    shas = done.stdout.split()
    return shas[0] if shas else None


def failing_line(output: str) -> str:
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    hit = [ln for ln in lines if FAILING_LINE.search(ln) and not ln.startswith(('FAILED', 'FAIL:', 'Traceback'))]
    return (hit or lines or [''])[-1][:300] if not hit else hit[0][:300]


def check(repo_dir: str, body: str, base: str, head: str, run: Callable = sh) -> Result:
    result = parse_body(body)
    if not result.slices and not result.no_test and not result.evidence:
        result.problems.append('the PR body declares no evidence: a Red section (each test the PR adds, with the failing output it had at the commit that '
                               'added it), "Verification run: <what the repo verify skill drove>", "Formal check: <model and rules>", or '
                               '"No test: prompt text|UI copy|config values|styling|layout" (the critic judges it). Ask "write nothing?" first')
        return result
    named, result.slices = result.slices, []
    for s in named:
        file, name = split_test(s['test'])
        sha = adding_commit(repo_dir, base, head, file, name)
        if sha is None:
            result.problems.append(f'{s["test"]} was not added by a commit of this PR (base..head names no commit that brings it in)')
            continue
        record = {**s, 'file': file, 'commit': sha, 'red': '', 'green': ''}
        result.slices.append(record)
        tmp = tempfile.mkdtemp(prefix='red-check-')
        try:
            at, tip = Path(tmp) / 'at', Path(tmp) / 'head'
            at.mkdir(), tip.mkdir()
            materialize(repo_dir, sha, at)
            argv = runner_for(at, s['test'])
            if argv is None:
                result.notes.append(f'{s["test"]}: no runner can be determined for {file} (checked: pytest/unittest, vitest/node --test, dart/flutter test), so its red was not run')
                continue
            code, out = run(argv, str(at))
            record['red'] = failing_line(out) if code else ''
            if code == 0:
                result.problems.append(f'{s["test"]} passes at the commit that added it ({sha[:9]}): it never failed, so it shows nothing; write the test first and commit it before the implementation')
                continue
            if WRONG_REASON.search(out):
                result.problems.append(f'{s["test"]} fails at {sha[:9]} for a missing import or symbol, not for the behaviour ({failing_line(out)}): '
                                       'give the behaviour a stub so the test fails on its assertion')
                continue
            materialize(repo_dir, head, tip)
            code, out = run(runner_for(tip, s['test']) or argv, str(tip))
            if code:
                result.problems.append(f'{s["test"]} fails at the head ({failing_line(out)})')
                continue
            record['green'] = 'passes at head'
        finally:
            subprocess.run(['rm', '-rf', tmp], check=False)      # shutil.rmtree spun for minutes on this Mac
    return result


def as_json(result: Result) -> str:
    return json.dumps({'slices': result.slices, 'evidence': result.evidence, 'no_test': result.no_test, 'notes': result.notes, 'problems': result.problems}, indent=2)
