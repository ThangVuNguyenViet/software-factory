"""The images and graphs of a PR's review page (sf#377), taken from what the repository already builds rather than redrawn here.

    capture(repo, screens, folder, base)  runs the repository's scripts/ship/capture-pairs.mjs (hackathon): it serves the base and
                                          the branch and writes pairs/<screen>-before.png and -after.png into `folder`
    load(folder, animate=...)             -> {'graphs': [{type, title, source, animated, fallback}], 'statechart': {...}, 'pairs': [...]}: the
                                          reviewer's folder/graphs.json (archify's JSON for each chart type the diff needs, and a
                                          /statechart model, pane/review_graphs.py) with the design diff's design-graphs.json, each
                                          finalized by archify; else the Mermaid fences of an older folder/system.md, each drawn by
                                          archify (pane/archify_graph.py). With archify on the Mac a graph it cannot draw is left
                                          off; without it each keeps its Mermaid and `fallback` says why
    load(folder)['reference']             the reference beside the built screen and the drift list; ['reuse'] the Base and its numbers
    zoom_js(repo)                         the pan-and-zoom script of scripts/ship/diagram-zoom.js, or ''

Code, no model call. Nothing here is hackathon's own: the scripts are called through their command line, so that lane can change
them as long as that stays. The module parses on Python 3.9.
"""

import base64
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archify_graph  # noqa: E402
import review_graphs  # noqa: E402

CAPTURE = Path('scripts/ship/capture-pairs.mjs')
ZOOM = Path('scripts/ship/diagram-zoom.js')
IMAGE_LIMIT = 2_000_000  # bytes: a larger image stays a link, so the page stays light
MERMAID_FENCE = re.compile(r'```mermaid\n(.*?)```', re.DOTALL)
HEADING = re.compile(r'^#{1,6}\s+(.*?)\s*$', re.MULTILINE)


def capture(repo, screens, folder, base, timeout=1800):
    """(ok, message). A repository without the capture script, or a failed capture, gives its pairs no images, never a failed run."""
    repo, screens = Path(repo), Path(screens)
    if not (repo / CAPTURE).is_file():
        return False, f'{repo} has no {CAPTURE}'
    if not screens.is_file():
        return False, f'no {screens}'
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    cmd = ['node', str(CAPTURE), str(screens), '--report', str(folder)] + (['--base', base] if base else [])
    try:
        done = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, check=False, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as why:
        return False, f'capture-pairs did not finish: {why}'
    return done.returncode == 0, (done.stderr or done.stdout).strip()[-600:]


def graphs(system_md):
    """Each Mermaid fence of a system.md, titled by the nearest heading above it."""
    found = []
    for fence in MERMAID_FENCE.finditer(system_md or ''):
        headings = HEADING.findall(system_md[: fence.start()])
        found.append({'title': headings[-1] if headings else '', 'source': fence.group(1).strip()})
    return found


def data_uri(path):
    data = Path(path).read_bytes()
    return 'data:image/png;base64,' + base64.b64encode(data).decode() if len(data) <= IMAGE_LIMIT else Path(path).resolve().as_uri()


def pairs(folder):
    shots = Path(folder) / 'pairs'
    out = []
    for before in sorted(shots.glob('*-before.png')) if shots.is_dir() else []:
        after = before.with_name(before.name[: -len('-before.png')] + '-after.png')
        if after.is_file():
            out.append({'screen': before.name[: -len('-before.png')], 'before': data_uri(before), 'after': data_uri(after)})
    return out


def reference(folder):
    """folder/reference/<name>.png (the artifact code captured) beside folder/built/<name>.png (the UI reviewer's capture at the same
    width), and the drift list folder/drift.json; {} when the ticket names no reference."""
    shots = Path(folder) / 'reference'
    found = []
    for ref in sorted(shots.glob('*.png')) if shots.is_dir() else []:
        built = Path(folder) / 'built' / ref.name
        found.append({'name': ref.stem, 'reference': data_uri(ref), 'built': data_uri(built) if built.is_file() else ''})
    if not found:
        return {}
    try:
        drift = json.loads((Path(folder) / 'drift.json').read_text()).get('items') or []
    except (OSError, ValueError, AttributeError):
        drift = []
    return {'shots': found, 'drift': [d for d in drift if isinstance(d, dict)]}


def reuse(folder):
    """The Reuse section's input from folder/base.json (written by matt-ticket base and gate), {} when there is none."""
    try:
        record = json.loads((Path(folder) / 'base.json').read_text())
    except (OSError, ValueError):
        return {}
    return {k: record.get(k) for k in ('base', 'max_rewrite', 'rewrite_reason')} | {'numbers': record.get('reuse') or {}}


def load(folder, animate=archify_graph.animate):
    folder = Path(folder) if folder else None
    if folder is None or not folder.is_dir():
        return {'graphs': [], 'pairs': [], 'reference': {}, 'reuse': {}}
    chosen = folder / 'graphs.json'
    check = None
    if chosen.is_file():  # the reviewer's archify graphs, chosen from the diff (pane/review_graphs.py)
        answer = review_graphs.parse(chosen.read_text())
        design = folder / 'design-graphs.json'  # the design diff's layers as archify architectures (design/design-diff.mjs)
        if design.is_file():
            answer['graphs'] += review_graphs.parse(design.read_text())['graphs']
        made = review_graphs.draw(answer, folder)
        drawn, check = made['graphs'], made['statechart']
    else:
        system = folder / 'system.md'
        drawn = [dict(g, animated=animate(g) if animate else '') for g in (graphs(system.read_text()) if system.is_file() else [])]
        if archify_graph.find():  # with archify on the Mac, a graph it could not draw shows archify's reason, never raw Mermaid
            said = review_graphs.NOT_DRAWN.format(why=archify_graph.why_not() or 'finalize did not pass')
            drawn = [g if g['animated'] else dict(g, not_drawn=said) for g in drawn]
        else:
            drawn = [dict(g, fallback=review_graphs.NO_ARCHIFY) for g in drawn]
    found = {'graphs': drawn, 'pairs': pairs(folder), 'reference': reference(folder), 'reuse': reuse(folder)}
    return {**found, 'statechart': check} if check else found


def zoom_js(repo):
    path = Path(repo) / ZOOM
    return path.read_text() if path.is_file() else ''
