"""Static rules on a PR's new or changed tests (owner, 6 Dec 2026; the useless-test research, classes 2, 5, 6, 9, 13, 16).

Plain code, no model call. Every finding but one is a flag the critic judges (equivalent cases and legitimate exceptions exist):
text-match on source, prompt or doc text; mocking the module under test; a test-only seam in production code; sleeps; a print in a test
that also asserts. An assertion-free test (no assert, expect, assertX or raises) is a hard fail: the PR goes back to its implementor."""
from __future__ import annotations

import ast
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import PurePosixPath

TEST_FILE = re.compile(r'(^|/)(test_[^/]*\.py|[^/]*_test\.py|[^/]*\.(test|spec)\.[cm]?[jt]sx?|[^/]*_test\.dart|tests?/[^/]*\.(py|[cm]?[jt]s))$')
SOURCE_FILE = re.compile(r'\.(py|[cm]?[jt]sx?|dart)$')
SEAM = re.compile(r"NODE_ENV\s*[=!]==?\s*['\"]test['\"]|process\.env\.(TEST|TESTING)\b|os\.environ.*(PYTEST_CURRENT_TEST|\bTESTING\b)|@visibleForTesting|\b_for_tests?\b|forTesting\b|__test_only", re.I)
SLEEP = re.compile(r'\btime\.sleep\(|\basyncio\.sleep\(|\bsleep\(\s*\d|setTimeout\(|Future\.delayed\(')
REPO_FILE_READ = re.compile(r'ROOT|__file__|__dirname|import\.meta|\bHERE\b|REPO')
ASSERT_JS = re.compile(r'\bexpect\(|\bassert(\.\w+)?\(|\bt\.(is|true|false|equal|deepEqual|assert\w*)\(|\.should\b|\bexpectLater\(|\bexpect\b\s*\(')


@dataclass
class Findings:
    hard: list = field(default_factory=list)     # assertion-free tests: the PR goes back to its implementor
    flags: list = field(default_factory=list)    # judged by the critic: not blocks


def sh(repo, *args) -> str:
    return subprocess.run(['git', '-C', repo, *args], capture_output=True, text=True, check=False).stdout


def added_lines(repo, base, head, path) -> set:
    """Line numbers (in head) the PR adds or changes in `path`."""
    lines = set()
    for m in re.finditer(r'^@@ -\S+ \+(\d+)(?:,(\d+))? @@', sh(repo, 'diff', '-U0', f'{base}..{head}', '--', path), re.M):
        start, count = int(m.group(1)), int(m.group(2) or 1)
        lines.update(range(start, start + count))
    return lines


def finding(rule, path, line, text) -> dict:
    return {'rule': rule, 'file': path, 'line': line, 'text': text.strip()[:200]}


def has_assertion_py(node) -> bool:
    for n in ast.walk(node):
        if isinstance(n, (ast.Assert,)):
            return True
        if isinstance(n, ast.Call):
            f = n.func
            name = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')
            if name.startswith(('assert', 'fail', 'expect')) or name in ('raises', 'warns'):
                return True
    return False


def python_findings(path, text, touched, out: Findings):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return
    # a helper (a non-test function or method) that asserts counts as an assertion for the tests that call it
    helpers = {n.name for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and not n.name.startswith('test') and has_assertion_py(n)}
    stem = re.sub(r'^test_|_test$', '', PurePosixPath(path).stem)
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) or not node.name.startswith('test'):
            continue
        span = set(range(node.lineno, (node.end_lineno or node.lineno) + 1))
        if not span & touched:
            continue
        body = ast.get_source_segment(text, node) or ''
        if not has_assertion_py(node) and not any(isinstance(c, ast.Call) and (getattr(c.func, 'attr', getattr(c.func, 'id', '')) in helpers) for c in ast.walk(node)):
            out.hard.append(finding('assertion-free', path, node.lineno, f'{node.name}: no assert, assertX, raises or fail'))
            continue
        if re.search(r'\bprint\(', body) and not re.search(r'\bassert', body):
            out.flags.append(finding('print-only', path, node.lineno, node.name))
        if re.search(r'read_text\(|\bopen\(|read_bytes\(', body) and REPO_FILE_READ.search(body) \
                and re.search(r'assertIn|assertRegex|assertNotIn|assert\s+[\'"].*\sin\s|re\.(search|match)\(', body):
            out.flags.append(finding('text-match', path, node.lineno, f'{node.name} reads a repo file and asserts words in its text'))
        for m in re.finditer(r'patch(?:\.object)?\(\s*[\'"]([\w.]+)[\'"]', body):
            segs = m.group(1).split('.')
            if any(s == stem or (len(s) > 3 and stem.endswith('_' + s)) for s in segs[:-1]):
                out.flags.append(finding('mocks-sut', path, node.lineno, f'{node.name} patches {m.group(1)}, in the module it tests'))


def balanced(text, start) -> int:
    """The index just past the `}` that closes the `{` at `start`, skipping strings, template literals and comments."""
    depth, i, n = 0, start, len(text)
    while i < n:
        c = text[i]
        if c in '\'"`':
            j = i + 1
            while j < n and text[j] != c:
                j += 2 if text[j] == '\\' else 1
            i = j + 1
            continue
        if text.startswith('//', i):
            i = text.find('\n', i) % (n + 1) if text.find('\n', i) >= 0 else n
            continue
        if text.startswith('/*', i):
            i = text.find('*/', i) + 2 if text.find('*/', i) >= 0 else n
            continue
        depth += (c == '{') - (c == '}')
        i += 1
        if depth == 0:
            return i
    return n


def js_blocks(text):
    """(line, name, body) of every it(...) / test(...) block: the body is the `{...}` after the callback's `=>` or `function(...)`."""
    for m in re.finditer(r"^[ \t]*(?:it|test)(?:\.\w+)?\(\s*([`'\"])(.*?)\1", text, re.M):
        arrow = re.compile(r'=>\s*\{|function\s*\w*\s*\([^)]*\)\s*\{').search(text, m.end())
        if not arrow:
            continue
        open_at = arrow.end() - 1
        yield text.count('\n', 0, m.start()) + 1, m.group(2), text[open_at:balanced(text, open_at)]


def js_findings(path, text, touched, out: Findings):
    stem = re.sub(r'\.(test|spec)$', '', PurePosixPath(path).stem)
    for line, name, body in js_blocks(text):
        if not set(range(line, line + body.count('\n') + 1)) & touched:
            continue
        if not ASSERT_JS.search(body):
            out.hard.append(finding('assertion-free', path, line, f'{name}: no expect or assert'))
            continue
        if re.search(r'readFileSync\(', body) and REPO_FILE_READ.search(body) and re.search(r'toContain|toMatch|includes\(|assert\.match', body):
            out.flags.append(finding('text-match', path, line, f'{name} reads a repo file and asserts words in its text'))
    for m in re.finditer(r"(?:vi|jest)\.mock\(\s*['\"]([^'\"]+)['\"]", text):
        if PurePosixPath(m.group(1)).stem == stem:
            out.flags.append(finding('mocks-sut', path, text.count('\n', 0, m.start()) + 1, f'mocks {m.group(1)}, the module under test'))


def scan(repo_dir: str, base: str, head: str) -> Findings:
    out = Findings()
    for path in sh(repo_dir, 'diff', '--name-only', '--diff-filter=AM', f'{base}..{head}').split():
        if not SOURCE_FILE.search(path):
            continue
        touched = added_lines(repo_dir, base, head, path)
        text = sh(repo_dir, 'show', f'{head}:{path}')
        if TEST_FILE.search(path):
            for n in sorted(touched):
                line = text.splitlines()[n - 1] if 0 < n <= len(text.splitlines()) else ''
                if SLEEP.search(line):
                    out.flags.append(finding('sleep', path, n, line))
            if path.endswith('.py'):
                python_findings(path, text, touched, out)
            elif not path.endswith('.dart'):
                js_findings(path, text, touched, out)
        else:
            for n in sorted(touched):
                line = text.splitlines()[n - 1] if 0 < n <= len(text.splitlines()) else ''
                if SEAM.search(line):
                    out.flags.append(finding('test-only-seam', path, n, line))
    return out
