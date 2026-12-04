"""The animated graphs of a review page (owner, 2026-11-26, fix 13, confirmed: archify's, as hackathon
docs/ui/flow-drawings/first-run.lifecycle.json): each Mermaid graph the page would show is authored again as archify JSON (a
sequenceDiagram an archify `sequence`; a flowchart or stateDiagram a `lifecycle` with the same preset (signal-flow), animation
(trace) and quality profile (showcase)), run through `archify finalize` (validate, deliver, check, browser-check), and the finalized
standalone HTML, with its Flow/Live toggle, Route, Lens, Export and legend, is embedded in the page. A reviewer's graphs come as
archify JSON already (pane/review_graphs.py); this module draws the Mermaid that is left (an older system.md, a Markdown note).

    find()                        -> the archify command line ([node, .../bin/archify.mjs]) or None
    parse(source)                 -> ({id: {label, cls, shape}}, [(from, to, label)]) of a flowchart or stateDiagram, or None
    lifecycle(source, title)      -> the archify lifecycle candidate, or None
    sequence(source, title)       -> the archify sequence candidate of a sequenceDiagram, or None
    finalize(candidate, command)  -> archify's finalized HTML of a candidate of any type, or '' (why_not() says why)
    chrome_path()                 -> the Chrome archify's browser-check drives, found as review/page-browser.mjs finds one, or None
    animate(graph, command=None)  -> the finalized archify HTML of a {title, source} graph, or ''
    node_ids(source)              -> {archify id: Mermaid id} of the nodes a drawing of source carries (s0.. or p0..)
    python3 libexec/archify_graph.py < graph.json   the same for other builders (hackathon scripts/ship/review-page.mjs)
    python3 libexec/archify_graph.py --json < graph.json   {"html", "ids"}: the drawing and node_ids, for review/pr-page.mjs

The states and transitions are read from the Mermaid source, the same input the static box is drawn from: the longest chain is
the main path, a `{}` node is a decision, a node marked `:::changed` is tagged `changed` and one marked `:::context` is neutral.
Code, no model call. The module parses on Python 3.9.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

CANDIDATES = (
    Path.home() / '.agents/skills/archify/bin/archify.mjs',
    Path.home() / '.claude/skills/archify/bin/archify.mjs',
)
LABEL_CHARS = 28  # archify grows a node to 200px, about 29 characters of label
EDGE_LABEL_CHARS = 18
ATTEMPTS = (  # (quality, edge labels, label characters, longest main path): finalize's too-wide and overlap refusals, in order
    ('showcase', True, LABEL_CHARS, None),
    ('showcase', True, 18, None),
    ('showcase', True, 18, 5),
    ('showcase', False, 14, 5),
    ('standard', False, 14, 4),
)
MARKER = 'data-archify-graph="1"'
BUDGET_TYPES = {'within': 'success', 'over': 'waiting', 'far': 'failure'}  # archify state types of a node's budget class

FLOWCHART = re.compile(r'^\s*(?:flowchart|graph)\b(?:\s+(TD|TB|LR|RL|BT))?', re.IGNORECASE)
# A link, its label in group 1 (`-->|text|`) or 2 to 4 (`-- text -->`, `-. text .->`, `== text ==>`); `<-->`, `<-.->` and `<==>` link both
# ways and are read in the order written.
ARROW = re.compile(
    r'\s*(?:<-->|<-\.->|<==>|-->|---|-\.->|-\.-|==>|===|--o|--x)\s*(?:\|([^|]*)\|)?\s*'
    r'|\s*--\s+([^|>]+?)\s+-->\s*'
    r'|\s*-\.\s+([^|>]+?)\s+\.->\s*'
    r'|\s*==\s+([^|>]+?)\s+==>\s*'
)
NODE = re.compile(
    r'^\s*([A-Za-z0-9_][\w-]*)\s*'
    r'(\(\[.*?\]\)|\[\[.*?\]\]|\[\(.*?\)\]|\(\(.*?\)\)|\[/.*?/\]|\[\\.*?\\\]|\[.*?\]|\(.*?\)|\{\{.*?\}\}|\{.*?\}|>.*?\])?'
    r'\s*(?::::\s*([\w-]+))?\s*$'
)
SKIP = re.compile(r'^\s*(?:%%|classDef\b|class\b|style\b|linkStyle\b|click\b|subgraph\b|end\s*$|direction\b)')


def find():
    """[node, archify.mjs], from $ARCHIFY_BIN or the installed skill; None without node or archify, or with ARCHIFY_BIN=none."""
    node = shutil.which('node')
    named = os.environ.get('ARCHIFY_BIN')
    if named == 'none':
        return None
    paths = [Path(named)] if named else list(CANDIDATES)
    for path in paths:
        if path.is_file() and node:
            return [node, str(path)]
    return None


def clean(text):
    text = re.sub(r'<br\s*/?>', ' ', text or '', flags=re.IGNORECASE)
    text = text.strip().strip('"').strip("'").strip()
    return re.sub(r'\s+', ' ', text.replace('&quot;', '"').replace('#quot;', '"'))


def short(text, limit):
    return text if len(text) <= limit else text[: limit - 1].rstrip() + '…'


def node_ref(part, nodes):
    """The id of one `A[label]:::class` reference, recording its label and class; None when it is not a node."""
    found = NODE.match(part.strip())
    if not found:
        return None
    ident, shape, cls = found.group(1), found.group(2), found.group(3)
    entry = nodes.setdefault(ident, {'label': ident, 'cls': ''})
    if shape:
        inner = shape
        while inner and inner[0] in '([{>/\\' and inner[-1] in ')]}/\\':
            inner = inner[1:-1]
        pieces = [clean(piece) for piece in re.split(r'<br\s*/?>', inner, flags=re.IGNORECASE)]
        pieces = [piece for piece in pieces if piece]
        notes = [piece[1:].strip() for piece in pieces[1:] if piece.startswith('#')]  # `#text` is the node's tag (step_measures marks)
        rest = [piece for piece in pieces[1:] if not piece.startswith('#')]
        entry['label'] = (pieces[0] if pieces else '') or ident
        if rest:
            entry['sub'] = ' '.join(rest)
        if notes:
            entry['tag'] = notes[0]
        entry['shape'] = shape
    if cls:
        entry['cls'] = cls
    return ident


STATE = re.compile(r'^\s*stateDiagram(?:-v2)?\b', re.IGNORECASE)
STATE_EDGE = re.compile(r'^\s*(\[\*\]|[\w-]+)\s*-->\s*(\[\*\]|[\w-]+)\s*(?::\s*(.*))?$')
STATE_NAME = re.compile(r'^\s*state\s+"([^"]+)"\s+as\s+([\w-]+)|^\s*([\w-]+)\s*:\s*(.+)$')


def parse_states(lines):
    """A Mermaid stateDiagram's states and transitions; [*] is the start and the end."""
    nodes, edges = {}, []
    for line in lines:
        found = STATE_EDGE.match(line)
        if found:
            ends = []
            for k, ident in enumerate(found.group(1, 2)):
                name = ('start' if k == 0 else 'done') if ident == '[*]' else ident
                nodes.setdefault(
                    name, {'label': 'Start' if name == 'start' and ident == '[*]' else 'Done' if ident == '[*]' else ident, 'cls': ''}
                )
                ends.append(name)
            edges.append((ends[0], ends[1], clean(found.group(3) or '')))
            continue
        named = STATE_NAME.match(line)
        if named and '-->' not in line:
            label, ident = (named.group(1), named.group(2)) if named.group(2) else (named.group(4), named.group(3))
            nodes.setdefault(ident, {'cls': ''})['label'] = clean(label)
    return (nodes, edges) if nodes and edges else None


def parse(source):
    """({id: {label, cls, shape}}, [(from, to, label)]) of a Mermaid flowchart or stateDiagram, or None for any other diagram."""
    lines = (source or '').strip().splitlines()
    if lines and STATE.match(lines[0]):
        return parse_states(lines[1:])
    if not lines or not FLOWCHART.match(lines[0]):
        return None
    nodes, edges = {}, []
    for raw in lines[1:]:
        for line in raw.split(';'):
            if not line.strip() or SKIP.match(line):
                continue
            pieces, last, labels = [], 0, []
            for arrow in ARROW.finditer(line):
                pieces.append(line[last : arrow.start()])
                labels.append(clean(next((g for g in arrow.groups() if g), '')))
                last = arrow.end()
            pieces.append(line[last:])
            groups = [[node_ref(p, nodes) for p in piece.split('&')] for piece in pieces]
            if any(None in group for group in groups):
                continue
            for k, label in enumerate(labels):
                for a in groups[k]:
                    for b in groups[k + 1]:
                        edges.append((a, b, label))
    return (nodes, edges) if nodes else None


def main_path(nodes, edges):
    """The longest chain of the flow (loops ignored), from a node with no way in: the lifecycle's happy path, left to right."""
    after = {n: [] for n in nodes}
    for a, b, _ in edges:
        if a != b:
            after[a].append(b)
    best = {}

    def longest(n, open_):
        if n in best:
            return best[n]
        tails = [longest(m, open_ | {n}) for m in after[n] if m not in open_]
        best[n] = [n] + max(tails, key=len, default=[])
        return best[n]

    starts = [n for n in nodes if not any(b == n for a, b, _ in edges if a != b)] or list(nodes)
    return max((longest(n, frozenset()) for n in starts), key=len)


def kind(ident, info, path):
    """An archify lifecycle state type: the first of the path starts it, a `{}` node decides, `:::context` is context."""
    if info.get('cls') == 'context':
        return 'neutral'
    if info.get('cls') in BUDGET_TYPES:  # a measured node (pane/step_measures.py): within, over or far over its budget
        return BUDGET_TYPES[info['cls']]
    if info.get('shape', '').startswith('{'):
        return 'decision'
    if path and ident == path[0]:
        return 'start'
    if ident == 'done' and info.get('label') == 'Done':
        return 'success'
    return 'active'


def lifecycle(source, title, labels=True, quality='showcase', chars=LABEL_CHARS, longest=None):
    """The archify lifecycle candidate of a Mermaid flowchart, styled as the person's model (hackathon
    docs/ui/flow-drawings/first-run.lifecycle.json: signal-flow, trace, showcase), or None for any other diagram."""
    parsed = parse(source)
    if parsed is None:
        return None
    nodes, edges = parsed
    path = main_path(nodes, edges)[: longest or None]
    if len(path) < 2:
        return None
    ids = {n: f's{i}' for i, n in enumerate(nodes)}
    states = []
    for n, info in nodes.items():
        state = {'id': ids[n], 'type': kind(n, info, path), 'label': short(info['label'], chars)}
        if info.get('cls') == 'changed':
            state['tag'] = 'changed'
        if info.get('sub'):
            state['sublabel'] = short(info['sub'], chars + 6)
        if info.get('tag'):
            state['tag'] = short(info['tag'], 24)
        states.append(state)
    transitions, seen = [], set()
    for k, (a, b, label) in enumerate(edges):
        if a == b or (a, b) in seen:
            continue
        seen.add((a, b))
        step = {'id': f't{k}', 'from': ids[a], 'to': ids[b]}
        if labels and label:
            step['label'] = short(label, EDGE_LABEL_CHARS)
        transitions.append(step)
    return {
        'schema_version': 3,
        'diagram_type': 'lifecycle',
        'meta': {
            'title': short(clean(title) or 'Flow', 80),
            'output': 'graph.html',
            'animation': 'trace',
            'visual_preset': 'signal-flow',
            'quality_profile': quality,
        },
        'mainPath': [ids[n] for n in path],
        'states': states,
        'transitions': transitions,
    }


def chrome_path():
    """The Chrome archify's browser-check drives, found the way review/page-browser.mjs finds the review pages' Chrome: $ARCHIFY_CHROME,
    $CHROME_PATH, a system Chrome or Chromium, then Playwright's own (~/Library/Caches/ms-playwright on a Mac, ~/.cache/ms-playwright on
    Linux), its headless shell included. None when there is none."""
    named = os.environ.get('ARCHIFY_CHROME') or os.environ.get('CHROME_PATH')
    found = [Path(named)] if named else []
    found += [Path(p) for p in (
        '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
        '/Applications/Chromium.app/Contents/MacOS/Chromium',
        '/usr/bin/google-chrome',
        '/usr/bin/google-chrome-stable',
        '/usr/bin/chromium',
        '/usr/bin/chromium-browser',
    )]  # fmt: skip
    for cache in (Path.home() / 'Library/Caches/ms-playwright', Path.home() / '.cache/ms-playwright'):
        if not cache.is_dir():
            continue
        for folder in sorted((d for d in cache.iterdir() if d.name.startswith('chromium')), reverse=True):
            found += [
                folder / 'chrome-mac/Chromium.app/Contents/MacOS/Chromium',
                folder / 'chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium',
                folder / 'chrome-linux/chrome',
                folder / 'chrome-linux64/chrome',
                folder / 'chrome-headless-shell-mac-arm64/chrome-headless-shell',
                folder / 'chrome-headless-shell-mac-x64/chrome-headless-shell',
                folder / 'chrome-headless-shell-linux64/chrome-headless-shell',
            ]
    return next((str(path) for path in found if path.is_file() and os.access(path, os.X_OK)), None)


def no_sandbox_needed():
    """Whether Chrome has to run without its sandbox here. Only on Linux, and only when the kernel will not give an unprivileged
    process the user namespace Chrome's sandbox needs: as root (Chrome refuses its sandbox as root), or with Ubuntu 23.10+'s AppArmor
    restriction or a kernel that turns unprivileged user namespaces off. Playwright's Chromium has no SUID helper to fall back on, so
    Chrome then exits with "No usable sandbox!" and archify's browser-check fails. The pages it opens are archify's own, built here."""
    if not sys.platform.startswith('linux'):
        return False
    if os.geteuid() == 0:
        return True
    for flag, blocked in (
        ('/proc/sys/kernel/apparmor_restrict_unprivileged_userns', '1'),
        ('/proc/sys/kernel/unprivileged_userns_clone', '0'),
    ):
        try:
            if Path(flag).read_text().strip() == blocked:
                return True
        except OSError:
            continue
    return False


def browser_env():
    """The environment archify's browser-check runs in: the Chrome chrome_path() finds as $ARCHIFY_CHROME, and on Linux, where the
    kernel blocks Chrome's sandbox, ARCHIFY_CHROME_NO_SANDBOX=1 (no_sandbox_needed says why)."""
    env = dict(os.environ)
    chrome = chrome_path()
    if chrome:
        env['ARCHIFY_CHROME'] = chrome
    if no_sandbox_needed() and 'ARCHIFY_CHROME_NO_SANDBOX' not in env:
        env['ARCHIFY_CHROME_NO_SANDBOX'] = '1'
    return env


_last = {'why': ''}


def why_not():
    """Why the last finalize drew nothing, in archify's own words ('' after one that passed)."""
    return _last['why']


def refusal(done):
    """archify's reason for a finalize that did not pass: its failed gate and first error."""
    try:
        said = json.loads(done.stdout)
    except ValueError:
        return (done.stderr or done.stdout).strip()[-300:] or f'archify finalize exited {done.returncode}'
    errors = [d.get('message', '') for d in said.get('diagnostics') or [] if d.get('severity') == 'error'] or [
        d.get('message', '') for d in said.get('diagnostics') or []
    ]
    stage = said.get('failedStage') or said.get('stage') or 'finalize'
    return f'{stage}: {errors[0] if errors else said.get("error") or said.get("status")}'[:400]


def finalize(candidate, command, timeout=180):
    """archify's finalized HTML for one candidate of its own diagram_type (validate, deliver, check and browser-check all passed), or ''
    with the reason in why_not()."""
    quality = candidate['meta']['quality_profile']
    with tempfile.TemporaryDirectory() as tmp:
        spec, out = Path(tmp) / 'graph.json', Path(tmp) / 'graph.html'
        spec.write_text(json.dumps(candidate))
        try:
            done = subprocess.run([*command, 'finalize', candidate.get('diagram_type') or 'lifecycle', str(spec), str(out), '--quality',
                                   quality, '--json'], cwd=tmp, capture_output=True, text=True, timeout=timeout, check=False,
                                  env=browser_env())  # fmt: skip
        except (OSError, subprocess.TimeoutExpired) as why:
            _last['why'] = f'archify finalize did not finish: {why}'
            return ''
        try:
            passed = json.loads(done.stdout).get('status') == 'pass'
        except ValueError:
            passed = False
        if done.returncode == 0 and passed and out.is_file():
            _last['why'] = ''
            return out.read_text()
        _last['why'] = refusal(done)
        return ''


SEQUENCE = re.compile(r'^\s*sequenceDiagram\b', re.IGNORECASE)
PARTICIPANT = re.compile(r'^\s*(?:participant|actor)\s+(\w+)(?:\s+as\s+(.+))?\s*$')
MESSAGE = re.compile(r'^\s*(\w+)\s*(-->>|->>|--\)|-\)|-->|->|--x|-x)\s*([+-]?)(\w+)\s*:\s*(.*)$')
SEQ_SKIP = re.compile(
    r'^\s*(?:%%|autonumber|activate|deactivate|note\b|loop\b|alt\b|else\b|opt\b|par\b|and\b|rect\b|critical\b|break\b|end\s*$)',
    re.IGNORECASE,
)
MESSAGE_STEP = 40


def sequence(source, title):
    """The archify sequence candidate of a Mermaid sequenceDiagram: its participants in order and its messages top to bottom, a dashed
    arrow (-->>, -->) a return. None for any other diagram."""
    lines = (source or '').strip().splitlines()
    if not lines or not SEQUENCE.match(lines[0]):
        return None
    names, messages = {}, []

    def participant(ident, label=None):
        names.setdefault(ident, clean(label) if label else ident)
        if label:
            names[ident] = clean(label)

    for line in lines[1:]:
        if SEQ_SKIP.match(line) or not line.strip():
            continue
        found = PARTICIPANT.match(line)
        if found:
            participant(found.group(1), found.group(2))
            continue
        found = MESSAGE.match(line)
        if found:
            a, arrow, _, b, label = found.groups()
            participant(a)
            participant(b)
            messages.append((a, b, clean(label) or 'call', arrow.startswith('--')))
    if len(names) < 2 or not messages:
        return None
    ids = {n: f'p{i}' for i, n in enumerate(names)}
    height = max(480, 230 + MESSAGE_STEP * len(messages))  # archify's reader fits a sequence about 1.6 times as wide as it is tall
    return {
        'schema_version': 1,
        'diagram_type': 'sequence',
        'meta': {
            'title': short(clean(title) or 'Calls', 80),
            'output': 'graph.html',
            'animation': 'trace',
            'quality_profile': 'showcase',
            'column_fit': 'spread',
            'viewBox': [max(int(height * 1.8), 180 * len(names)), height],
        },
        'participants': [{'id': ids[n], 'type': 'backend', 'label': short(label, LABEL_CHARS)} for n, label in names.items()],
        'messages': [
            {
                'id': f'm{k}',
                'from': ids[a],
                'to': ids[b],
                'y': 170 + MESSAGE_STEP * k,
                'label': short(label, 40),
                **({'variant': 'return'} if back else {}),
            }
            for k, (a, b, label, back) in enumerate(messages)
        ],
    }


def candidate(source, title):
    """The archify candidate of a Mermaid graph by its kind: a sequenceDiagram a sequence, a flowchart or stateDiagram a lifecycle;
    None for any other."""
    return sequence(source, title) or lifecycle(source, title)


def animate_source(source, title, command, marks=()):
    """The finalized archify lifecycle of a flowchart or stateDiagram source, trying ATTEMPTS in order; `marks` are node ids drawn as
    failure states (a state the /statechart check found breaking a rule). '' when none passes."""
    for quality, labels, chars, longest in ATTEMPTS:
        candidate = lifecycle(source, title, labels, quality, chars, longest)
        if candidate is None:
            return ''
        ids = {f's{i}': n for i, n in enumerate((parse(source) or ({}, []))[0])}
        for state in candidate['states']:
            if ids.get(state['id']) in marks:
                state['type'] = 'failure'
        page = finalize(candidate, command)
        if page:
            return page
    return ''


def node_ids(source):
    """{archify id: Mermaid id} of the nodes a drawing of `source` carries: a sequence's participants (p0..), else a flowchart's or
    stateDiagram's states (s0..), in the order sequence() and lifecycle() number them. {} for any other diagram."""
    lines = (source or '').strip().splitlines()
    if lines and SEQUENCE.match(lines[0]):
        names = {}
        for line in lines[1:]:
            if SEQ_SKIP.match(line) or not line.strip():
                continue
            found = PARTICIPANT.match(line)
            if found:
                names.setdefault(found.group(1), True)
                continue
            found = MESSAGE.match(line)
            if found:
                names.setdefault(found.group(1), True)
                names.setdefault(found.group(4), True)
        return {f'p{i}': n for i, n in enumerate(names)}
    return {f's{i}': n for i, n in enumerate((parse(source) or ({}, []))[0])}


def animate(graph, command=None):
    """The finalized archify HTML of a {title, source} graph; '' when archify is missing, the graph is not a flowchart, or no
    candidate passes finalize. ATTEMPTS go from the full graph at showcase to shorter labels, a shorter main path, no edge labels."""
    command = command or find()
    if not command:
        return ''
    drawn = sequence(graph.get('source', ''), graph.get('title', ''))
    if drawn:
        return finalize(drawn, command) or finalize({**drawn, 'meta': {**drawn['meta'], 'quality_profile': 'standard'}}, command)
    return animate_source(graph.get('source', ''), graph.get('title', ''), command)


if __name__ == '__main__':
    # The command line other builders call (hackathon scripts/ship/review-page.mjs): a {title, source} graph as JSON on stdin, its
    # archify HTML on stdout; exit 1 with nothing printed, and archify's reason on stderr, when the page keeps its Mermaid box.
    # --json prints {"html", "ids"} instead, the ids naming which Mermaid node each archify node is (review/pr-page.mjs).
    graph = json.loads(sys.stdin.read() or '{}')
    drawn = animate(graph)
    if '--json' in sys.argv[1:]:
        sys.stdout.write(json.dumps({'html': drawn, 'ids': node_ids(graph.get('source', '')) if drawn else {}}))
    else:
        sys.stdout.write(drawn)
    if not drawn and why_not():
        sys.stderr.write(why_not() + '\n')
    sys.exit(0 if drawn else 1)
