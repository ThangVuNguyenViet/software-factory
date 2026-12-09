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
from typing import Callable, Iterable, Optional

# a red that is only a missing module, name or attribute says nothing about the behaviour (tdd skill: "fail on the behaviour, not on a missing symbol")
WRONG_REASON = re.compile(r'ImportError|ModuleNotFoundError|NameError|Cannot find module|ERR_MODULE_NOT_FOUND|is not defined|SyntaxError|'
                          r"module '[^']*' has no attribute|Could not find|Undefined name|no tests ran|Ran 0 tests|No tests found|Failed to load", re.I)
# the check's own setup is missing (the test runner is not installed where the test runs): the slice is "not checked", never a problem (sf#657)
RUNNER_MISSING = re.compile(r"Cannot find package '(vitest|jest|@playwright/test)'|No module named '?(pytest)|Could not find package \"(test)\"|"
                            r"(\S+): command not found|(\S+) could not run: \[Errno 2\]", re.I)
ASSERTED = re.compile(r'AssertionError|AssertError')
# the file each language's runner reads, which marks a package folder (sf#657)
MANIFESTS = {'js': ('package.json', 'orca-plugin.json'), 'dart': ('pubspec.yaml',), 'py': ('pyproject.toml', 'setup.cfg', 'pytest.ini', 'tox.ini')}
DEPS = ('node_modules', '.venv', '.dart_tool')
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


def language(file: str) -> Optional[str]:
    if file.endswith('.py'):
        return 'py'
    if file.endswith(('.mjs', '.js', '.ts', '.tsx', '.cjs')):
        return 'js'
    if file.endswith('_test.dart'):
        return 'dart'
    return None


def package_folder(root: Path, file: str) -> Path:
    """The nearest folder at or above `file`, inside `root`, holding its language's manifest; `root` when none."""
    names = MANIFESTS.get(language(file) or '', ())
    folder = (root / file).parent
    while folder != root and root in folder.parents:
        if any((folder / name).is_file() for name in names):
            return folder
        folder = folder.parent
    return root


def js_pattern(name: str) -> str:
    """A JavaScript RegExp that matches `name` as written: its pattern characters escaped, spaces left alone."""
    return re.sub(r'[.*+?^${}()|[\]\\/]', lambda match: '\\' + match.group(0), name)


def runner_for(root: Path, test: str) -> Optional[tuple]:
    """(argv, cwd): the command that runs one test and the folder it runs from, read from the test's package folder the way its own tests
    run; paths in argv are relative to cwd. None when no runner can be determined."""
    file, name = split_test(test)
    lang = language(file)
    if lang is None:
        return None
    cwd = package_folder(root, file)
    rel = (root / file).relative_to(cwd).as_posix()
    leaf = name.split('::')[-1]
    if lang == 'py':
        path = root / file
        text = path.read_text(errors='replace') if path.is_file() else ''
        if re.search(r'^\s*(import pytest|from pytest)', text, re.M):
            return [sys.executable, '-m', 'pytest', '-x', '-q', f'{rel}::{name}'], cwd
        dotted = '.'.join([rel[:-3].replace('/', '.'), *name.split('::')])
        return [sys.executable, '-m', 'unittest', dotted], cwd
    if lang == 'js':
        if (cwd / 'orca-plugin.json').is_file():      # its tests import orca/testing, which only `orca plugin test` resolves (sf#797)
            return [sys.executable, str(Path(__file__).with_name('plugintest.py')), leaf], cwd
        pkg = cwd / 'package.json'
        if pkg.is_file() and 'vitest' in pkg.read_text(errors='replace'):
            return ['npx', 'vitest', 'run', rel, '-t', js_pattern(leaf)], cwd    # -t is a pattern: a name with ( ) must match itself
        return ['node', '--test', f'--test-name-pattern={re.escape(leaf)}', rel], cwd
    pubspec = cwd / 'pubspec.yaml'
    flutter = pubspec.is_file() and 'sdk: flutter' in pubspec.read_text(errors='replace')
    return ['flutter' if flutter else 'dart', 'test', rel, '--plain-name', leaf], cwd


def link_deps(repo: str, into: Path, package: str = '') -> None:
    """Link the live checkout's installed dependencies (node_modules, .venv, .dart_tool) of one folder (repo-relative) into the copy."""
    live, copy = Path(repo) / package, into / package
    for name in DEPS:
        if (live / name).exists() and copy.is_dir() and not (copy / name).exists() and not (copy / name).is_symlink():
            (copy / name).symlink_to((live / name).resolve())


def materialize(repo: str, sha: str, into: Path, packages: Iterable[str] = ()) -> Path:
    """The tree at `sha` in a temp folder (git archive: no worktree is created); node_modules, .venv and .dart_tool linked in at the root
    and at each package folder (repo-relative)."""
    packed = subprocess.run(['git', '-C', repo, 'archive', sha], capture_output=True, check=True).stdout
    subprocess.run(['tar', '-x', '-f', '-', '-C', str(into)], input=packed, check=True)
    for package in ('', *packages):
        link_deps(repo, into, package)
    return into


def escaped_forms(name: str) -> list:
    """The name as shown, then as a quoted string literal writes it ('\\'' for ', and the same for " and `), sf#657."""
    forms = [name]
    for quote in ("'", '"', '`'):
        if quote in name:
            form = name.replace(quote, '\\' + quote)
            if form not in forms:
                forms.append(form)
    if sum(q in name for q in "'\"`") > 1:
        form = name
        for quote in ("'", '"', '`'):
            form = form.replace(quote, '\\' + quote)
        if form not in forms:
            forms.append(form)
    return forms


def adding_commit(repo: str, base: str, head: str, file: str, name: str) -> Optional[str]:
    """The earliest commit of base..head that brings the test's name, or one of its source-escaped forms, into its file (git pickaxe)."""
    leaf = name.split('::')[-1]
    def pickaxe(forms) -> set:
        found = set()
        for form in forms:
            done = subprocess.run(['git', '-C', repo, 'log', '--format=%H', f'-S{form}', f'{base}..{head}', '--', file],
                                  capture_output=True, text=True, check=False)
            found.update(done.stdout.split())
        return found
    found = pickaxe(escaped_forms(leaf))
    # A formatter may split a long name into adjacent string literals (Dart, paino PR #222): then its opening words, the longest
    # run of at least four that a commit brings in, stand for it.
    words = leaf.split(' ')
    for cut in range(len(words) - 1, 3, -1):
        if found:
            break
        found = pickaxe(escaped_forms(' '.join(words[:cut])))
    if not found:
        return None
    order = subprocess.run(['git', '-C', repo, 'rev-list', '--reverse', '--topo-order', f'{base}..{head}'], capture_output=True, text=True, check=False).stdout.split()
    return next((sha for sha in order if sha in found), sorted(found)[0])


def runner_missing(output: str, folder: str) -> Optional[str]:
    """Why the check's own runner could not run here, or None (sf#657)."""
    hit = RUNNER_MISSING.search(output)
    if not hit or ASSERTED.search(output):     # the test ran and an assertion failed: its text may only quote such a message
        return None
    runner = next(g for g in hit.groups() if g)
    return f'{runner} is not installed in {folder or "the repository root"}'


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
            found = runner_for(at, s['test'])
            if found is None:
                result.notes.append(f'{s["test"]}: no runner can be determined for {file} (checked: pytest/unittest, vitest/node --test, dart/flutter test), so its red was not run')
                continue
            argv, cwd = found
            package = '' if cwd == at else cwd.relative_to(at).as_posix()
            link_deps(repo_dir, at, package)
            code, out = run(argv, str(cwd))
            missing = runner_missing(out, package) if code else None
            if missing:
                record['red'] = f'not checked: {missing}'
                result.notes.append(f'{s["test"]}: not checked at {sha[:9]}: {missing}, so its red was not run (the critic and the review page see it)')
                continue
            record['red'] = failing_line(out) if code else ''
            if code == 0:
                result.problems.append(f'{s["test"]} passes at the commit that added it ({sha[:9]}): it never failed, so it shows nothing; write the test first and commit it before the implementation')
                continue
            if WRONG_REASON.search(out) and not ASSERTED.match(failing_line(out)):     # an assertion's values may quote such a message
                result.problems.append(f'{s["test"]} fails at {sha[:9]} for a missing import or symbol, not for the behaviour ({failing_line(out)}): '
                                       'give the behaviour a stub so the test fails on its assertion')
                continue
            materialize(repo_dir, head, tip, [package] if package else [])
            argv, cwd = runner_for(tip, s['test']) or (argv, tip / package)
            code, out = run(argv, str(cwd))
            missing = runner_missing(out, package) if code else None
            if missing:
                record['green'] = f'not checked: {missing}'
                result.notes.append(f'{s["test"]}: not checked at the head: {missing}')
                continue
            if code:
                result.problems.append(f'{s["test"]} fails at the head ({failing_line(out)})')
                continue
            record['green'] = 'passes at head'
        finally:
            subprocess.run(['rm', '-rf', tmp], check=False)      # shutil.rmtree spun for minutes on this Mac
    return result


def as_json(result: Result) -> str:
    return json.dumps({'slices': result.slices, 'evidence': result.evidence, 'no_test': result.no_test, 'notes': result.notes, 'problems': result.problems}, indent=2)
