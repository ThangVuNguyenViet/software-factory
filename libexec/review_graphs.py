"""The graphs of a review page, chosen from the diff and drawn by archify (T-5, owner 2026-11-27: "the agent should look at the diff
and choose the suitable chart, and anything Mermaid must be drawn with archify").

The choice has a part code makes and a part the reviewer makes. Code reads the diff and says which archify chart types the change
needs (`required`); the reviewer (procedures/ticket/assets/graphs.md, the sf-matt-ticket reviewer) reads the change and writes each
chart as archify's own JSON for its type, as many as the change needs and at least the ones code named. Code then checks the answer
(`problems`: every needed type is there, each candidate passes `archify validate` for its type, a state change carries a TLA+ model)
and draws it (`draw`: `archify finalize` for each graph, and the /statechart skill's check of the model, whose report goes on the
page and whose chart archify draws as a lifecycle).

    required(diff)                 -> [{type, why, files, statechart}]: a new API call a sequence, a migration an erd, a new module an
                                      architecture, a pipeline a workflow, a change to states or transitions a lifecycle and a
                                      statechart check
    parse(text)                    -> the reviewer's answer {graphs: [{type, title, candidate, mermaid}], statechart: {spec, cfg, view}}
    problems(answer, needs)        -> what is wrong with the answer, in words; [] when it can be drawn
    draw(answer, folder)           -> {graphs: [{type, title, source, animated, fallback}], statechart: {...} or None}
    statechart_lifecycle(chart)    -> the archify lifecycle of a statechart chart.mmd, a state that breaks a rule a failure state

    python3 pane/review_graphs.py required --diff diff.patch
    python3 pane/review_graphs.py check --diff diff.patch --graphs graphs.json      exit 1 naming each problem
    python3 pane/review_graphs.py draw --graphs graphs.json --out drawn.json

Without archify on the Mac a graph shows the Mermaid the reviewer gave with it, and the page says archify is not installed; with
archify, no graph is a Mermaid box. Code, no model call. Parses on Python 3.9.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify_graph  # noqa: E402

TYPES = ('architecture', 'workflow', 'sequence', 'dataflow', 'lifecycle', 'erd', 'class', 'tree', 'timeline', 'waterfall')
NO_ARCHIFY = 'archify is not installed on this Mac, so this graph is drawn from its Mermaid source.'
NO_TLC = 'The state check did not run: statechart or TLC is not installed on this Mac.'
NOT_DRAWN = 'archify could not draw this graph: {why}'

# The kinds of change a diff holds, in the order the page shows their charts --------------------------------------------------------

CODE = ('.py', '.mjs', '.js', '.cjs', '.ts', '.tsx', '.jsx', '.dart', '.go', '.rs', '.swift', '.kt', '.java', '.rb', '.sh')
SCRIPT_DIRS = ('bin/', 'libexec/', 'pane/steps/')
TESTISH = re.compile(r'(^|/)(tests?|__tests__|fixtures?)/|(^|/)test_[^/]*$|[._-]test\.[a-z]+$|_test\.[a-z]+$')
API = re.compile(
    r'\b(?:requests|httpx|aiohttp|axios)\.(?:get|post|put|patch|delete|request)\s*\(|\bfetch\s*\(|\burlopen\s*\(|\bhttp\.client\b'
    r'|@(?:app|router|api)\.(?:get|post|put|patch|delete|route)\b|\b(?:app|router)\.(?:get|post|put|patch|delete)\s*\('
    r"|['\"]gh['\"]\s*,\s*['\"]api['\"]|\bgh api\b|\bhttps?://[^\s'\"]*/api/"
)
MIGRATION_PATH = re.compile(r'(^|/)(migrations?|migrate|schema)(/|\.)|\.sql$|schema\.prisma$|(^|/)models?\.py$')
MIGRATION_LINE = re.compile(r'\b(?:CREATE|ALTER|DROP)\s+TABLE\b|\bADD\s+COLUMN\b|\bmigrations\.(?:AddField|CreateModel)\b', re.IGNORECASE)
STATE_LINE = re.compile(
    r"""\[\s*['"](?:status|state|phase|stage)['"]\s*\]\s*=[^=]|\b(?:status|state|phase)\s*[:=]\s*['"][\w -]+['"]"""
    r'|\bstateDiagram\b|^\s*(?:outcomes|transitions)\s*:|\bINVARIANT\b'
)
STATE_PATH = re.compile(r'\.profile\.ya?ml$|(^|/)sdlc\.json$|\.tla$')
PIPELINE_PATH = re.compile(r'(^|/)\.github/workflows/|(^|/)ship\.json$|(^|/)loop\.ya?ml$|(^|/)Makefile$|(^|/)Dockerfile$')

WHY = {
    'sequence': 'it adds or changes a call to another service',
    'erd': 'it changes stored tables or fields',
    'architecture': 'it adds a module, script or service',
    'workflow': 'it changes a pipeline or the steps of a run',
    'lifecycle': 'it changes states or the moves between them',
}


def files_of(diff):
    """[{path, new, added: [lines], removed: [lines]}] of a unified diff."""
    files, current = [], None
    for line in (diff or '').splitlines():
        if line.startswith('diff --git '):
            found = re.match(r'diff --git a/(.*?) b/(.*)$', line)
            current = {'path': found.group(2) if found else line.split()[-1][2:], 'new': False, 'added': [], 'removed': []}
            files.append(current)
        elif current is None:
            continue
        elif line.startswith('new file mode'):
            current['new'] = True
        elif line.startswith('+++ ') or line.startswith('--- '):
            continue
        elif line.startswith('+'):
            current['added'].append(line[1:])
        elif line.startswith('-'):
            current['removed'].append(line[1:])
    return files


def is_code(path):
    return path.endswith(CODE) or (path.startswith(SCRIPT_DIRS) and '.' not in Path(path).name)


def required(diff):
    """The archify chart types the diff needs, each with why in the owner's words and the files that need it."""
    found = {}

    def need(kind, path):
        found.setdefault(kind, []).append(path)

    for f in files_of(diff):
        path, changed = f['path'], f['added'] + f['removed']
        if path.endswith(('.md', '.txt', '.html', '.css', '.png', '.svg', '.lock')) or TESTISH.search(path):
            continue
        if any(API.search(line) for line in f['added']):
            need('sequence', path)
        if (
            MIGRATION_PATH.search(path)
            and (f['new'] or any(MIGRATION_LINE.search(line) for line in changed))
            or any(MIGRATION_LINE.search(line) for line in changed)
        ):
            need('erd', path)
        if f['new'] and is_code(path):
            need('architecture', path)
        if PIPELINE_PATH.search(path):
            need('workflow', path)
        if STATE_PATH.search(path) or any(STATE_LINE.search(line) for line in changed):
            need('lifecycle', path)
    order = ('architecture', 'sequence', 'erd', 'workflow', 'lifecycle')
    return [
        {'type': kind, 'why': WHY[kind], 'files': sorted(set(found[kind])), 'statechart': kind == 'lifecycle'}
        for kind in order
        if kind in found
    ]


def needs_text(needs):
    """The needs as lines for the reviewer's prompt."""
    if not needs:
        return '- none from the diff alone: draw what the change needs, or answer {"graphs": []} when nothing behind the screens changed'
    lines = [f'- `{n["type"]}`: {n["why"]} ({", ".join(n["files"][:4])}{" ..." if len(n["files"]) > 4 else ""})' for n in needs]
    if any(n['statechart'] for n in needs):
        lines.append(
            '- a `statechart` model: the states and moves this change touches as TLA+ (spec, cfg, view), each rule the owner agrees to as an INVARIANT'
        )
    return '\n'.join(lines)


# The reviewer's answer -------------------------------------------------------------------------------------------------------------


def parse(text):
    """The answer as {graphs: [...], statechart: {...}?}: JSON, or the first JSON object in the text; {graphs: []} for none."""
    if isinstance(text, dict):
        value = text
    else:
        try:
            value = json.loads(text or '')
        except ValueError:
            found = re.search(r'\{.*\}', text or '', flags=re.DOTALL)
            try:
                value = json.loads(found.group(0)) if found else {}
            except ValueError:
                value = {}
    if isinstance(value, dict) and isinstance(value.get('graphs'), str):  # an answer keyed as {"graphs": "<json>"}
        inner = parse(value['graphs'])
        value = {**value, **inner}
    if not isinstance(value, dict) or not isinstance(value.get('graphs'), list):
        value = {**(value if isinstance(value, dict) else {}), 'graphs': []}
    value['graphs'] = [g for g in value['graphs'] if isinstance(g, dict)]
    return value


def archify():
    """The archify command line, or None (pane/archify_graph.py find)."""
    return archify_graph.find()


def validate(kind, candidate, command, timeout=120):
    """'' when archify validate takes the candidate for its type, else archify's own message."""
    with tempfile.TemporaryDirectory() as tmp:
        spec = Path(tmp) / 'graph.json'
        spec.write_text(json.dumps(portable(candidate)))
        try:
            done = subprocess.run([*command, 'validate', kind, str(spec), '--json'], cwd=tmp, capture_output=True, text=True,
                                  timeout=timeout, check=False)  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as why:
            return f'archify validate did not finish: {why}'
    try:
        said = json.loads(done.stdout)
    except ValueError:
        return (done.stderr or done.stdout).strip()[-400:] or f'archify validate exited {done.returncode}'
    if said.get('ok'):
        return ''
    return str(said.get('error') or [d.get('message') for d in said.get('diagnostics') or []])[:600]


DEFAULT = object()


def problems(answer, needs, command=DEFAULT):
    """What is wrong with the answer, each in words. `command` is archify's (found when not given; None skips archify validate)."""
    answer = parse(answer)
    command = archify() if command is DEFAULT else command
    said = []
    given = [g.get('type') for g in answer['graphs']]
    for need in needs:
        if need['type'] not in given:
            said.append(f'no {need["type"]} graph, and the change needs one: {need["why"]} ({", ".join(need["files"][:4])})')
        if need.get('statechart') and not (answer.get('statechart') or {}).get('spec'):
            said.append(f'no statechart model (spec, cfg, view), and the change needs one: {need["why"]}')
    for k, graph in enumerate(answer['graphs'], 1):
        kind, candidate = graph.get('type'), graph.get('candidate')
        name = f'graph {k} ({kind})'
        if kind not in TYPES:
            said.append(f'graph {k}: {kind!r} is not an archify type; use one of {", ".join(TYPES)}')
            continue
        if not isinstance(candidate, dict):
            said.append(f'{name}: no archify candidate')
            continue
        if candidate.get('diagram_type') != kind:
            said.append(f'{name}: its candidate has diagram_type {candidate.get("diagram_type")!r}, not {kind!r}')
            continue
        if command:
            wrong = validate(kind, candidate, command)
            if wrong:
                said.append(f'{name}: archify validate refused it: {wrong}')
    return said


# Drawing ----------------------------------------------------------------------------------------------------------------------------


def portable(candidate):
    """The candidate with the output archify writes in its own folder and a quality profile."""
    meta = dict(candidate.get('meta') or {})
    meta['output'] = 'graph.html'
    meta.setdefault('quality_profile', 'showcase')
    meta.setdefault('title', 'Graph')
    return {**candidate, 'meta': meta}


def finalized(candidate, command):
    """archify's finalized HTML of a candidate of any type: at its own quality, then at standard; '' when neither passes."""
    candidate = portable(candidate)
    for quality in dict.fromkeys((candidate['meta']['quality_profile'], 'standard')):
        page = archify_graph.finalize({**candidate, 'meta': {**candidate['meta'], 'quality_profile': quality}}, command)
        if page:
            return page
    return ''


def statechart_tool():
    """(command, env) of the /statechart skill with TLC, or None. $STATECHART_BIN names the script (none: never), $TLA2TOOLS and
    $JAVA name TLC, else the jar and java under ~/.local/share/statechart-tools or ~/.dsh/tools, else mise installs them."""
    named = os.environ.get('STATECHART_BIN')
    if named == 'none':
        return None
    script = Path(named) if named else Path.home() / '.agents/skills/statechart/scripts/statechart'
    if not script.is_file():
        return None
    env = {}
    if not os.environ.get('TLA2TOOLS'):
        for folder in (Path.home() / '.local/share/statechart-tools', Path.home() / '.dsh/tools'):
            jar = folder / 'tla2tools.jar'
            if jar.is_file():
                env['TLA2TOOLS'] = str(jar)
                java = folder / 'jdk/bin/java'
                if java.is_file() and not os.environ.get('JAVA'):
                    env['JAVA'] = str(java)
                break
        else:
            if not shutil.which('mise'):
                return None
    if not os.environ.get('JAVA') and 'JAVA' not in env and not shutil.which('java') and 'TLA2TOOLS' in env:
        return None
    return [str(script)], env


BREAKS = re.compile(r'^## (\S+) breaks\s*$', re.MULTILINE)


def run_statechart(model, timeout=600):
    """The /statechart check of {spec, cfg, view}: {ran, report, chart, broken, title, reason}."""
    tool = statechart_tool()
    if not tool:
        return {'ran': False, 'report': '', 'chart': '', 'broken': [], 'reason': NO_TLC}
    command, env = tool
    spec = model.get('spec') or ''
    found = re.search(r'MODULE\s+(\w+)', spec)
    name = found.group(1) if found else 'Change'
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        (folder / f'{name}.tla').write_text(spec)
        (folder / f'{name}.cfg').write_text(model.get('cfg') or '')
        args = [*command, str(folder / f'{name}.tla'), '--out', str(folder / 'out')]
        if model.get('view'):
            (folder / 'view.mjs').write_text(model['view'])
            args += ['--view', str(folder / 'view.mjs')]
        try:
            done = subprocess.run(args, cwd=tmp, capture_output=True, text=True, timeout=timeout, check=False, env={**os.environ, **env})
        except (OSError, subprocess.TimeoutExpired) as why:
            return {'ran': False, 'report': '', 'chart': '', 'broken': [], 'reason': f'The state check did not finish: {why}'}
        report = folder / 'out' / 'report.md'
        if done.returncode not in (0, 1) or not report.is_file():
            said = (done.stderr or done.stdout).strip()[-600:]
            return {'ran': False, 'report': '', 'chart': '', 'broken': [], 'reason': f'The state check stopped: {said}'}
        text = report.read_text()
        chart = folder / 'out' / 'chart.mmd'
        title = re.search(r'^title:\s*"?(.*?)"?\s*$', chart.read_text(), re.MULTILINE) if chart.is_file() else None
        return {'ran': True, 'report': text.strip(), 'chart': chart.read_text() if chart.is_file() else '',
                'broken': BREAKS.findall(text), 'title': title.group(1) if title else name, 'reason': ''}  # fmt: skip


LEGEND = re.compile(r'^\s*state\s+"Legend"\s+as\s+\w+\s*\{.*?^\s*\}\s*$', re.MULTILINE | re.DOTALL)
FRONT = re.compile(r'^---\n.*?\n---\n', re.DOTALL)
MARK = re.compile(r'^\s*class\s+([\w,]+)\s+(breaks|mayBreak)\s*$', re.MULTILINE)


def statechart_source(chart):
    """(source, marked ids) of a statechart chart.mmd: its states and arrows with the title, the Legend and the classes left out, and
    the states that break a rule (or may)."""
    marked = {ident for found in MARK.finditer(chart) for ident in found.group(1).split(',')}
    body = LEGEND.sub('', FRONT.sub('', chart))
    lines = [line for line in body.splitlines() if not re.match(r'^\s*(?:class|classDef|direction)\b', line)]
    return '\n'.join(lines), marked


def statechart_lifecycle(chart, title):
    """The archify lifecycle candidate of a statechart chart.mmd, each state that breaks a rule a failure state; None without states."""
    source, marked = statechart_source(chart)
    candidate = archify_graph.lifecycle(source, title or 'States')
    if not candidate:
        return None
    ids = {f's{i}': n for i, n in enumerate(archify_graph.parse(source)[0])}
    for state in candidate['states']:
        if ids.get(state['id']) in marked:
            state['type'] = 'failure'
    return candidate


def draw(answer, folder=None, command=DEFAULT):
    """{graphs, statechart} for the page. Each graph: {type, title, source, animated, fallback, not_drawn}: `animated` archify's
    finalized page; `fallback` the reason a graph shows its Mermaid (only when archify is not installed); `not_drawn` archify's own
    reason when it is installed and finalize failed (no browser, a candidate it refuses), which the page shows in the graph's place,
    never a Mermaid box. `statechart` is the check's report and its chart drawn by archify, or None."""
    answer = parse(answer)
    command = archify() if command is DEFAULT else command
    graphs = []
    for k, graph in enumerate(answer['graphs'], 1):
        kind, candidate = graph.get('type') or '', graph.get('candidate') or {}
        title = graph.get('title') or (candidate.get('meta') or {}).get('title') or f'Graph {k}'
        source = graph.get('mermaid') or ''
        if not command:
            if source:
                graphs.append({'type': kind, 'title': title, 'source': source, 'animated': '', 'fallback': NO_ARCHIFY})
            continue
        fits = kind in TYPES and candidate.get('diagram_type') == kind
        page = finalized(candidate, command) if fits else ''
        why = '' if page else (archify_graph.why_not() if fits else f'its candidate is not an archify {kind or "graph"}')
        graphs.append({'type': kind, 'title': title, 'source': source or json.dumps(candidate, indent=1), 'animated': page,
                       'fallback': '', 'not_drawn': NOT_DRAWN.format(why=why or 'finalize did not pass') if not page else ''})  # fmt: skip
        if not page:
            print(f'review_graphs: graph {k} ({kind}, {title}): {graphs[-1]["not_drawn"]}', file=sys.stderr)
    check = None
    if (answer.get('statechart') or {}).get('spec'):
        check = run_statechart(answer['statechart'])
        check['animated'], check['fallback'] = '', ''
        if check['ran'] and check['chart']:
            if command:
                source, marked = statechart_source(check['chart'])
                check['animated'] = archify_graph.animate_source(source, check.get('title') or 'States', command, marked)
                if not check['animated']:
                    check['not_drawn'] = NOT_DRAWN.format(why=archify_graph.why_not() or 'finalize did not pass')
            else:
                check['fallback'] = NO_ARCHIFY
    if folder:
        Path(folder).mkdir(parents=True, exist_ok=True)
        if check:
            (Path(folder) / 'statechart-report.md').write_text((check.get('report') or check.get('reason') or '') + '\n')
    return {'graphs': graphs, 'statechart': check}


def main(argv):
    import argparse

    parser = argparse.ArgumentParser(prog='review_graphs.py')
    parser.add_argument('command', choices=('required', 'check', 'draw'))
    parser.add_argument('--diff')
    parser.add_argument('--graphs')
    parser.add_argument('--out')
    args = parser.parse_args(argv)
    diff = Path(args.diff).read_text() if args.diff else ''
    if args.command == 'required':
        print(json.dumps(required(diff), indent=1))
        return 0
    answer = parse(Path(args.graphs).read_text() if args.graphs else '')
    if args.command == 'check':
        said = problems(answer, required(diff))
        for line in said:
            print(line)
        return 1 if said else 0
    drawn = draw(answer, Path(args.out).parent if args.out else None)
    text = json.dumps(drawn)
    if args.out:
        Path(args.out).write_text(text)
    else:
        print(text)
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
