"""The review page of a PR (sf#367; owner 2026-11-26: one page per PR, `render(..., title=, lead=)`), drawn by code from its real
`gh pr diff`, never described by an agent. Without `title` it draws several PRs on one page, as below.

    render(batch_id, map_ref, prs, unchanged=(), zoom_js='', title=None, lead=None) -> html

1. a system view first: one diagram of which modules each PR touches, how many lines it adds and removes there, and which
   modules more than one PR touches, then the same as a table with the files each PR adds or deletes;
2. each PR's diff, unified, syntax-highlighted, one collapsible block per file; a PR that only removes is summarised by file;
3. one verdict line per PR: Approved, or its Must-Fix list, and whether it still merges cleanly on main; then each finding as a
   question of 3 answers (the rule allows 3 to 5), the change itself recommended (pane/choices.py), from the reviewer's
   findings.json ({title, why, change, smaller, keep}) or, without one, from each Must-Fix item.

Each section, finding, graph and the screens carry an id and take a comment (pane/page_comments.py) that reaches the PR's builder.

The page is a live HTML file opened with `runpane panels open --file` (sf#377, scripts allowed there; Pane's Summary sandbox is not
used), and the Approvals card carries only the decision and a link to it. Per PR the order is (owner, 2026-11-26, fix 13): its graphs
(from the one fresh reviewer's system.md: archify's finalized animated lifecycle when pane/archify_graph.py drew it, else Mermaid),
then "Built on top of <base>" (the Reuse table, what is new on top, then the Base and the build on one Base/Built slider, the drift
list under it), then the UI before/after pairs, each on the Now/After slider of the hackathon's scripts/ship/review-page.mjs, then
the diff, collapsed. That is a UI PR (one with captured screens, `is_ui`). A text-only PR (docs, AGENTS.md, config, code with no
screen; owner, 2026-11-26: "FOR TEXT DIFF ... IT IS CALLED DIFF LIKE A PULL REQUEST DIFF") has no screens section and no slider:
its diff comes right after the verdict, open, every file open, like a pull request's. A page that shows a before and an after with
no slider, a UI section with no slider, or a text section whose diff is closed is refused (MissingSlider, shape_problems). A page with no Mermaid
graph and no slider runs no script and loads nothing. Each `pr` is a dict with number, url, title, ref, head, summary, review,
diff and conflicts, and optionally findings ([{title, why, change, smaller, keep}]), graphs ([{title, source, animated}]), pairs ([{screen, before, after}], image data URIs),
reference ({shots: [{name, reference, built}], drift: [{where, what, width, status}]}: the Base's screen and the built screen at
the same width, and the drift list), reuse ({base: [{value, path, where}], numbers: {base_lines, kept, deleted, new, share}, max_rewrite, rewrite_reason})
tables ([{title, head, rows, note}], measured numbers drawn after the graphs) and updated (a revised page, after the
owner sent changes back). `unchanged` lists the tickets whose work was already in place: [{ref, summary}]. The module parses on
Python 3.9 (macOS's /usr/bin/python3).
"""

import hashlib
import html
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import choices as choices_rule

FILE_LINES = 400  # diff lines shown per file; the rest is counted and left to GitHub
PAGE_LINES = 8000  # diff lines shown on the whole page, so the page stays well under Pane's 4 MiB Summary limit
OPEN_BELOW = 60  # a file with fewer changed lines than this starts open

# Diffs ---------------------------------------------------------------------------------------------------------------------------


def parse_diff(text):
    """One dict per file of a `git diff`: path, old_path, status, additions, deletions, binary, and its lines from the first hunk."""
    files, current, in_hunk = [], None, False
    for line in (text or '').splitlines():
        if line.startswith('diff --git '):
            found = re.match(r'diff --git a/(.*) b/(.*)$', line)
            old, new = (found.group(1), found.group(2)) if found else ('', line[len('diff --git ') :])
            current = {'path': new, 'old_path': old, 'status': 'modified', 'additions': 0, 'deletions': 0, 'binary': False, 'lines': []}
            files.append(current)
            in_hunk = False
            continue
        if current is None:
            continue
        if in_hunk and not line.startswith('@@'):
            if line.startswith('+'):
                current['additions'] += 1
            elif line.startswith('-'):
                current['deletions'] += 1
            elif line.startswith('\\'):
                continue
            current['lines'].append(line)
            continue
        if line.startswith('@@'):
            in_hunk = True
            current['lines'].append(line)
        elif line.startswith('new file mode'):
            current['status'] = 'added'
        elif line.startswith('deleted file mode'):
            current['status'] = 'deleted'
        elif line.startswith('rename from '):
            current['status'], current['old_path'] = 'renamed', line[len('rename from ') :]
        elif line.startswith('rename to '):
            current['path'] = line[len('rename to ') :]
        elif line.startswith('Binary files'):
            current['binary'] = True
        elif line.startswith('+++ ') and line[4:] != '/dev/null':
            current['path'] = line[6:] if line.startswith('+++ b/') else line[4:]
        elif line.startswith('--- ') and line[4:] != '/dev/null':
            current['old_path'] = line[6:] if line.startswith('--- a/') else line[4:]
    for file in files:
        if file['status'] != 'renamed':
            file['old_path'] = file['old_path'] if file['status'] != 'added' else ''
    return files


def module(path):
    """A file's module: its first two folders, `(root)` for a file at the top."""
    folders = path.split('/')[:-1]
    return '/'.join(folders[:2]) if folders else '(root)'


MUST_FIX_LABEL = re.compile(
    r'^(?P<indent>[ \t]*)(?P<lead>#{1,6}[ \t]+|[-*+][ \t]+|\d+[.)][ \t]+)?(?P<bold>\**)[ \t]*must[- ]?fix(?:es)?\b[ \t]*'
    r'(?:\((?P<paren>[^)]*)\))?[ \t]*\**[ \t]*(?P<colon>:?)[ \t]*\**[ \t]*(?P<rest>.*?)[ \t]*$',
    re.IGNORECASE,
)
LIST_ITEM = re.compile(r'^(?P<indent>[ \t]*)(?:[-*+]|\d+[.)])[ \t]+(?P<text>.*?)[ \t]*$')
SECTION_END = re.compile(r'^[ \t]*(?:#{1,6}[ \t]|\*\*[^*]+\*\*:?[ \t]*$)')
NONE_VALUE = re.compile(r'^[\s*_`.:(\[-]*(?:none|nothing|n/?a|0)\b', re.IGNORECASE)


def must_fix(review):
    """The Must-Fix items of a two-axis review; none means approved. A Must-Fix label (a heading, a bold line or a list item)
    carries its item on the same line, or a list under it; `none`, `nothing`, `n/a` and `(none)` say there is nothing."""
    lines = (review or '').splitlines()
    items, k = [], 0
    while k < len(lines):
        found = MUST_FIX_LABEL.match(lines[k])
        k += 1
        if not found or not (found.group('lead') or found.group('bold') or found.group('colon')):
            continue
        if NONE_VALUE.match(found.group('paren') or '') or NONE_VALUE.match(found.group('rest')):
            continue
        heading = (found.group('lead') or '').startswith('#')
        if found.group('rest') and not heading:
            items.append(found.group('rest'))
            continue
        under, k = section(lines, k, None if heading or not found.group('lead') else len(found.group('indent').expandtabs()))
        items += under
    return items


def section(lines, k, nested_below):
    """The items under a label from line k, and the line after them: the top list's items, else the first line of prose. Under
    a list-item label (`nested_below` is its indent) only the lines indented deeper; under a heading or bold line, up to the next."""
    found, prose, depth = [], [], None
    while k < len(lines):
        line = lines[k]
        if line.strip():
            indent = len(line) - len(line.lstrip())
            if nested_below is not None and indent <= nested_below:
                break
            if nested_below is None and SECTION_END.match(line):
                break
            item = LIST_ITEM.match(line)
            if not found and not prose and NONE_VALUE.match(item.group('text') if item else line.strip()):
                # The label's first content says there is nothing (baron #91: "Must-Fix" then "None.", then the items it
                # resolved): what follows lists resolved items, never must-fix ones.
                return [], skip_section(lines, k + 1, nested_below)
            if item and (depth is None or len(item.group('indent').expandtabs()) <= depth):
                depth = len(item.group('indent').expandtabs())
                found.append(item.group('text'))
            elif not item and depth is None:
                prose.append(line.strip())
        k += 1
    if not found and prose:
        found = prose[:1]
    return [text for text in found if not NONE_VALUE.match(text)], k


def skip_section(lines, k, nested_below):
    """The line after the section that starts at line k, read as `section` reads it."""
    while k < len(lines):
        line = lines[k]
        if line.strip():
            indent = len(line) - len(line.lstrip())
            if nested_below is not None and indent <= nested_below:
                break
            if nested_below is None and SECTION_END.match(line):
                break
        k += 1
    return k


# Highlighting --------------------------------------------------------------------------------------------------------------------

KEYWORDS = {
    'and', 'as', 'async', 'await', 'break', 'case', 'catch', 'class', 'const', 'continue', 'def', 'default', 'del', 'do', 'elif',
    'else', 'except', 'export', 'extends', 'false', 'False', 'finally', 'for', 'from', 'function', 'if', 'import', 'in', 'is',
    'lambda', 'let', 'new', 'None', 'not', 'null', 'or', 'pass', 'raise', 'return', 'static', 'switch', 'this', 'throw', 'true',
    'True', 'try', 'type', 'undefined', 'var', 'void', 'while', 'with', 'yield', 'fi', 'then', 'esac', 'local', 'echo', 'exit',
}  # fmt: skip
TOKEN = re.compile(
    r'(?P<str>"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`)'
    r'|(?P<com>(?:#|//).*$)'
    r'|(?P<num>\b\d[\d_.]*\b)'
    r'|(?P<word>\b[A-Za-z_][A-Za-z0-9_]*\b)'
)
COMMENTS_BY_SUFFIX = {'#': ('.py', '.sh', '.yaml', '.yml', '.toml', '.rb', ''), '//': ('.js', '.mjs', '.cjs', '.ts', '.tsx', '.jsx', '.dart', '.go', '.rs', '.swift', '.kt', '.java', '.c', '.h', '.css')}  # fmt: skip
PLAIN = ('.md', '.txt', '.json', '.html', '.csv', '.lock')


def highlight(code, path):
    """One line of code as HTML: strings, comments, numbers and keywords marked, everything escaped. Markdown and data stay plain."""
    if path.endswith(PLAIN):
        return html.escape(code)
    suffix = '.' + path.rsplit('.', 1)[1] if '.' in path.rsplit('/', 1)[-1] else ''
    out, last = [], 0
    for found in TOKEN.finditer(code):
        kind = found.lastgroup
        text = found.group(0)
        if kind == 'com' and suffix not in COMMENTS_BY_SUFFIX['#' if text.startswith('#') else '//']:
            continue
        if kind == 'word' and text not in KEYWORDS:
            continue
        out.append(html.escape(code[last : found.start()]))
        out.append(f'<span class="tok-{"kw" if kind == "word" else kind}">{html.escape(text)}</span>')
        last = found.end()
    out.append(html.escape(code[last:]))
    return ''.join(out)


# The page ------------------------------------------------------------------------------------------------------------------------

STYLE = """
:root{--bg:#fff;--text:#1f2328;--muted:#59636e;--line:#d1d9e0;--add:#e6ffec;--addx:#1a7f37;--del:#ffebe9;--delx:#cf222e;
--hunk:#ddf4ff;--warn:#9a6700;--warnbg:#fff8c5;--code:#f6f8fa;--kw:#8250df;--str:#0a3069;--com:#6e7781;--num:#0550ae}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--text:#e6edf3;--muted:#9198a1;--line:#3d444d;--add:#12261e;--addx:#3fb950;
--del:#25171c;--delx:#f85149;--hunk:#121d2f;--warn:#d29922;--warnbg:#2e2a1a;--code:#161b22;--kw:#d2a8ff;--str:#a5d6ff;--com:#8b949e;--num:#79c0ff}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{max-width:1200px;margin:0 auto;padding:20px 16px 48px}h1{font-size:22px;margin:0 0 4px}h2{font-size:18px;margin:32px 0 8px}
h3{font-size:15px;margin:16px 0 6px}.muted{color:var(--muted)}a{color:inherit}
nav ol{padding-left:20px;margin:8px 0}nav li{margin:2px 0}
.verdict{margin:6px 0;padding:6px 10px;border-radius:6px;background:var(--add)}.verdict.fix{background:var(--del)}
.badge{display:inline-block;font-size:12px;font-weight:600;border-radius:6px;padding:1px 8px;margin-left:6px;color:var(--warn);background:var(--warnbg)}
.num-add{color:var(--addx)}.num-del{color:var(--delx)}
table{border-collapse:collapse;width:100%;margin:6px 0}th,td{text-align:left;padding:4px 8px;border-bottom:1px solid var(--line);vertical-align:top}
th{font-size:12px;color:var(--muted);font-weight:600}td code{word-break:break-all}
svg{max-width:100%;height:auto;display:block;margin:8px 0}svg text{fill:var(--text);font:12px -apple-system,system-ui,sans-serif}
svg .box{fill:var(--code);stroke:var(--line)}svg .shared{stroke:var(--warn);stroke-width:2}
details.file{border:1px solid var(--line);border-radius:6px;margin:8px 0;overflow:hidden}
details.file>summary{cursor:pointer;padding:6px 10px;background:var(--code);font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace}
table.diff{font:12px/1.45 ui-monospace,SFMono-Regular,Menlo,monospace;margin:0;table-layout:fixed}
table.diff td{border:0;padding:0 8px;white-space:pre-wrap;word-break:break-all}table.diff td.ln{width:48px;color:var(--muted);text-align:right;user-select:none}
table.diff td.sg{width:16px;user-select:none}tr.add td{background:var(--add)}tr.del td{background:var(--del)}tr.hunk td{background:var(--hunk);color:var(--muted)}
.tok-kw{color:var(--kw)}.tok-str{color:var(--str)}.tok-com{color:var(--com);font-style:italic}.tok-num{color:var(--num)}
.cut{padding:6px 10px;color:var(--muted)}
.updated{color:#0a3069;background:#ddf4ff}.graph,.pairs{margin:10px 0}
.pair{margin:8px 0}.pair h4{margin:8px 0 4px;font-size:13px}pre.mermaid{background:transparent;margin:0}
ul.drift li.open{color:var(--delx)}ul.drift li.fixed{color:var(--muted);text-decoration:line-through}
.reuse .flag{background:var(--del);padding:6px 10px;border-radius:6px}
.zoombox{border:1px solid var(--line);border-radius:6px;overflow:auto}
.tag{font:500 12px ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted)}
.compare{position:relative;line-height:0;overflow:hidden;--at:50%}.compare img{display:block;width:100%;height:auto;border:1px solid var(--line)}
.compare .top{position:absolute;inset:0;width:100%;clip-path:inset(0 calc(100% - var(--at)) 0 0)}
.compare .line{position:absolute;top:0;bottom:0;left:var(--at);width:2px;background:var(--num)}
.slider{display:grid;grid-template-columns:auto 1fr auto;gap:10px;align-items:center;margin:4px 0 12px}
input[type=range]{width:100%;accent-color:var(--num)}
iframe.archify{display:block;width:100%;height:560px;border:1px solid var(--line);border-radius:6px;background:var(--code)}
.groups td:first-child{white-space:nowrap}
.finding{border:1px solid var(--line);border-radius:6px;padding:4px 12px;margin:8px 0}ol.answers{padding-left:20px}ol.answers li{margin:4px 0}
ol.answers li.rec strong{color:var(--addx)}
details.diffs>summary{cursor:pointer;font-weight:600;margin:10px 0}
"""

STATUS_WORD = {'added': 'added', 'deleted': 'deleted', 'renamed': 'renamed', 'modified': ''}


def e(text):
    return html.escape(str(text), quote=True)


def counts(additions, deletions):
    return f'<span class="num-add">+{additions}</span> <span class="num-del">−{deletions}</span>'


def findings(pr):
    """The PR's findings as questions of 3 answers (pane/choices.py): the reviewer's findings.json when it wrote one, else each
    free-text Must-Fix item turned into one (the change, a smaller change, or keep it as it is with its cost)."""
    written = pr.get('findings') or []
    if written:
        return [choices_rule.finding_question(f, f'f{k}') for k, f in enumerate(written, 1)]
    return [choices_rule.must_fix_question(item, f'f{k}') for k, item in enumerate(must_fix(pr.get('review')), 1)]


def findings_html(pr):
    rows = []
    for k, q in enumerate(findings(pr), 1):
        answers = ''.join(
            f'<li{" class=rec" if c.get("recommended") else ""}><strong>{e(c["label"])}</strong>'
            f'{" <span class=badge>Recommended</span>" if c.get("recommended") else ""}<div class="muted">{e(c.get("detail", ""))}</div></li>'
            for c in q['choices']
        )
        why = f'<p class="muted">{e(q["why"])}</p>' if q.get('why') else ''
        rows.append(
            f'<div class="finding" id="pr-{pr["number"]}-finding-{k}" data-comment-anchor><h3>Finding {k}: {e(q["title"])}</h3>{why}<ol class="answers">{answers}</ol></div>'
        )
    return f'<div class="findings">{"".join(rows)}</div>' if rows else ''


def verdict(pr):
    items = must_fix(pr.get('review'))
    line = ('Must-Fix: ' + '; '.join(items)) if items else 'Approved on Standards and Spec'
    if not (pr.get('review') or '').strip():
        line = 'No review recorded'
    conflict = '<span class="badge">Conflicts with main: send back to rebase</span>' if pr.get('conflicts') else ''
    return f'<p class="verdict{" fix" if items or pr.get("conflicts") else ""}">{e(line)}{conflict}</p>'


def system_view(prs):
    """The batch as one diagram: each PR on the left, each module it touches on the right, a line per pair as thick as the lines
    changed there, green when it mostly adds and red when it mostly removes; a module more than one PR touches is outlined."""
    touched = {}  # module -> {pr number: [additions, deletions, added files, deleted files]}
    for pr in prs:
        for file in pr['files']:
            cell = touched.setdefault(module(file['path']), {}).setdefault(pr['number'], [0, 0, [], []])
            cell[0] += file['additions']
            cell[1] += file['deletions']
            if file['status'] == 'added':
                cell[2].append(file['path'])
            if file['status'] == 'deleted':
                cell[3].append(file['path'])
    modules = sorted(touched, key=lambda name: (-len(touched[name]), name))
    row, top = 34, 24
    height = top + max(len(prs), len(modules), 1) * row + 10
    left_w, right_x, width = 260, 600, 900
    pr_y = {pr['number']: top + i * row for i, pr in enumerate(prs)}
    mod_y = {name: top + i * row for i, name in enumerate(modules)}
    biggest = max([sum(c[:2]) for cells in touched.values() for c in cells.values()] or [1]) or 1
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Which modules each PR changes">']
    parts.append(f'<text x="8" y="14" class="muted">PRs</text><text x="{right_x}" y="14">Modules</text>')
    for name in modules:
        for number, (adds, dels, _, _) in touched[name].items():
            stroke = 'var(--addx)' if adds >= 2 * dels else 'var(--delx)' if dels >= 2 * adds else 'var(--muted)'
            thick = 1.5 + 8 * (adds + dels) / biggest
            y1, y2 = pr_y[number] + 12, mod_y[name] + 12
            parts.append(
                f'<path d="M{left_w},{y1} C{(left_w + right_x) / 2},{y1} {(left_w + right_x) / 2},{y2} {right_x},{y2}" '
                f'fill="none" stroke="{stroke}" stroke-opacity=".7" stroke-width="{thick:.1f}"/>'
            )
    for pr in prs:
        y = pr_y[pr['number']]
        title = f'#{pr["number"]} {pr.get("title", "")}'
        title = title if len(title) <= 34 else title[:33] + '…'
        parts.append(f'<a href="#pr-{pr["number"]}"><rect class="box" x="4" y="{y}" width="{left_w - 4}" height="24" rx="5"/>')
        parts.append(f'<text x="12" y="{y + 16}">{e(title)}</text></a>')
    for name in modules:
        y = mod_y[name]
        adds = sum(c[0] for c in touched[name].values())
        dels = sum(c[1] for c in touched[name].values())
        shared = ' shared' if len(touched[name]) > 1 else ''
        parts.append(f'<rect class="box{shared}" x="{right_x}" y="{y}" width="{width - right_x - 4}" height="24" rx="5"/>')
        parts.append(
            f'<text x="{right_x + 8}" y="{y + 16}">{e(name)}</text>'
            f'<text x="{width - 12}" y="{y + 16}" text-anchor="end">+{adds} −{dels}</text>'
        )
    parts.append('</svg>')
    rows = []
    for name in modules:
        for number, (adds, dels, added, deleted) in sorted(touched[name].items()):
            what = ''.join(f'<div>adds <code>{e(p)}</code></div>' for p in added)
            what += ''.join(f'<div>deletes <code>{e(p)}</code></div>' for p in deleted)
            rows.append(
                f'<tr><td>{e(name)}</td><td><a href="#pr-{number}">#{number}</a></td><td>{counts(adds, dels)}</td><td>{what}</td></tr>'
            )
    shared = [name for name in modules if len(touched[name]) > 1]
    note = (
        f'<p>More than one PR changes {", ".join(f"<strong>{e(n)}</strong>" for n in shared)} (outlined); merge order matters there.</p>'
        if shared else ''
    )  # fmt: skip
    table = '<table><thead><tr><th>Module</th><th>PR</th><th>Lines</th><th>Files added or deleted</th></tr></thead>'
    return (
        f'<section id="system"><h2>The batch as a system</h2>{"".join(parts)}{note}{table}<tbody>{"".join(rows)}</tbody></table></section>'
    )


def file_block(file, budget, opened=False):
    """One file's diff as a collapsible table, open when `opened` or small; returns (html, lines shown)."""
    changed = file['additions'] + file['deletions']
    title = f'<code>{e(file["path"])}</code>'
    if file['status'] == 'renamed':
        title = f'<code>{e(file["old_path"])}</code> → {title}'
    word = STATUS_WORD.get(file['status'], '')
    head = f'<summary>{title} {counts(file["additions"], file["deletions"])}{f" · {word}" if word else ""}</summary>'
    if file['binary']:
        return f'<details class="file">{head}<p class="cut">Binary file; open it on GitHub.</p></details>', 0
    limit = min(FILE_LINES, max(budget, 0))
    shown, rows, old_no, new_no = file['lines'][:limit], [], 0, 0
    for line in shown:
        if line.startswith('@@'):
            found = re.match(r'@@ -(\d+)(?:,\d+)? \+(\d+)', line)
            old_no, new_no = (int(found.group(1)), int(found.group(2))) if found else (0, 0)
            rows.append(f'<tr class="hunk"><td class="ln"></td><td class="ln"></td><td class="sg"></td><td>{e(line)}</td></tr>')
            continue
        sign, code = line[:1], line[1:]
        if sign == '+':
            rows.append(
                f'<tr class="add"><td class="ln"></td><td class="ln">{new_no}</td><td class="sg">+</td><td>{highlight(code, file["path"])}</td></tr>'
            )
            new_no += 1
        elif sign == '-':
            rows.append(
                f'<tr class="del"><td class="ln">{old_no}</td><td class="ln"></td><td class="sg">−</td><td>{highlight(code, file["path"])}</td></tr>'
            )
            old_no += 1
        else:
            rows.append(
                f'<tr><td class="ln">{old_no}</td><td class="ln">{new_no}</td><td class="sg"></td><td>{highlight(code, file["path"])}</td></tr>'
            )
            old_no, new_no = old_no + 1, new_no + 1
    left = len(file['lines']) - len(shown)
    cut = f'<p class="cut">{left} more lines in this file; open it on GitHub.</p>' if left else ''
    opened = ' open' if opened or changed < OPEN_BELOW else ''
    return f'<details class="file"{opened}>{head}<table class="diff">{"".join(rows)}</table>{cut}</details>', len(shown)


def graphs_html(pr):
    """The PR's graphs, of the archify types the diff called for (pane/review_graphs.py). A graph archify drew (`animated`) is its
    finalized page, embedded whole so its Flow/Live toggle, Route, Lens, Export and legend work, with its source under it. Only when
    archify is not installed does a graph show its Mermaid in a pan-and-zoom box, with that reason (`fallback`) above it; when archify
    is installed but could not draw it, archify's own reason (`not_drawn`) stands in its place. Then the
    /statechart check of a state change (pr['statechart']): its chart drawn by archify and its report, the shortest path to each
    broken rule."""
    out = []
    for k, graph in enumerate(pr.get('graphs') or [], 1):
        title = f'<h3>{e(graph.get("title") or f"Graph {k}")}</h3>'
        anchor = f'id="pr-{pr["number"]}-graph-{k}" data-comment-anchor'
        if graph.get('animated'):
            out.append(
                f'<div class="graph" {anchor}>{title}<iframe class="archify" {ARCHIFY_MARKER} title="{e(graph.get("title") or "Graph")}" '
                f'srcdoc="{e(graph["animated"])}"></iframe><details><summary class="muted">Source</summary>'
                f'<pre>{e(graph.get("source") or "")}</pre></details></div>'
            )
            continue
        if graph.get('not_drawn'):  # archify is installed but could not draw it: its reason in the graph's place, never Mermaid
            out.append(f'<div class="graph" {anchor}>{title}<p class="verdict fix">{e(graph["not_drawn"])}</p></div>')
            continue
        reason = f'<p class="muted">{e(graph["fallback"])}</p>' if graph.get('fallback') else ''
        out.append(
            f'<div class="graph" {anchor}>{title}{reason}<div class="zoombox"><pre class="mermaid">{e(graph["source"])}</pre></div></div>'
        )
    out.append(statechart_html(pr))
    return ''.join(out)


def statechart_html(pr):
    """The /statechart check of the change's states: the chart archify drew from it, then its report; the reason when it did not run."""
    check = pr.get('statechart') or None
    if not check:
        return ''
    anchor = f'id="pr-{pr["number"]}-statechart" data-comment-anchor'
    if not check.get('ran'):
        return f'<div class="graph statechart" {anchor}><h3>State check</h3><p class="muted">{e(check.get("reason") or "")}</p></div>'
    broken = check.get('broken') or []
    verdict_line = (
        f'<p class="verdict fix">Breaks {e(", ".join(broken))}: the shortest path to each is below.</p>'
        if broken
        else '<p class="verdict">Every rule holds in every state the model reaches.</p>'
    )
    chart = ''
    if check.get('animated'):
        chart = f'<iframe class="archify" {ARCHIFY_MARKER} title="State check" srcdoc="{e(check["animated"])}"></iframe>'
    elif check.get('not_drawn'):
        chart = f'<p class="verdict fix">{e(check["not_drawn"])}</p>'
    elif check.get('chart'):
        reason = f'<p class="muted">{e(check["fallback"])}</p>' if check.get('fallback') else ''
        chart = f'{reason}<div class="zoombox"><pre class="mermaid">{e(check["chart"])}</pre></div>'
    return (f'<div class="graph statechart" {anchor}><h3>State check</h3>{verdict_line}{chart}'
            f'<pre class="report">{e(check.get("report") or "")}</pre></div>')  # fmt: skip


def tables_html(pr):
    """A PR's measured numbers, after its graphs (token retro 1: the measure on the page): pr['tables'] is [{title, head: [..],
    rows: [[..]], note}], drawn as given."""
    parts = []
    for table in pr.get('tables') or []:
        head = ''.join(f'<th>{e(cell)}</th>' for cell in table.get('head') or [])
        rows = ''.join('<tr>' + ''.join(f'<td>{e(cell)}</td>' for cell in row) + '</tr>' for row in table.get('rows') or [])
        note = f'<p class="muted">{e(table["note"])}</p>' if table.get('note') else ''
        parts.append(
            f'<div class="numbers"><h3>{e(table.get("title", ""))}</h3><table><thead><tr>{head}</tr></thead><tbody>{rows}</tbody></table>{note}</div>'
        )
    return ''.join(parts)


def compare_html(name, before, after, index=0, words=('Now', 'After')):
    """One screen as the hackathon review page shows it (scripts/ship/review-page.mjs `screenSection`, the same markup and CSS): the
    after laid over the before, and a range input that moves the line between them."""
    left, right = words
    return (
        f'<div class="pair"><h4>{e(name)}</h4><div class="compare" style="--at:50%"><img src="{e(before)}" alt="{e(name)}: {e(left.lower())}">'
        f'<img class="top" src="{e(after)}" alt="{e(name)}: {e(right.lower())}"><div class="line"></div></div>'
        f'<div class="slider"><span class="tag">{e(left)}</span><input type="range" min="0" max="100" value="50" '
        f'aria-label="Move between {e(left.lower())} and {e(right.lower())}, screen {index + 1}"><span class="tag">{e(right)}</span></div></div>'
    )


def pairs_html(pr):
    """The screens the PR changes, each before and after on one Now/After slider."""
    rows = ''.join(compare_html(p['screen'], p['before'], p['after'], k) for k, p in enumerate(pr.get('pairs') or []))
    return (
        f'<div class="pairs" id="pr-{pr["number"]}-screens" data-comment-anchor><h3>Screens before and after</h3>{rows}</div>'
        if rows
        else ''
    )


def base_name(pr):
    """What the work is built on, as the ticket's Base line names it (pane/ticket_base.py): its paths, branches or artifact URLs."""
    bases = (pr.get('reuse') or {}).get('base') or []
    named = [b.get('path') or b.get('value') for b in bases if b.get('path') or b.get('value')]
    return ', '.join(named) or 'the Base'


GROUPS = (  # (what, test on a file path): a file goes to the first that matches, and the page lists them in this order
    ('Tests', re.compile(r'(^|/)(tests?|__tests__|spec)/|[._-](test|spec)\.[^/]+$')),
    ('EN/VI strings', re.compile(r'(^|/)(i18n|locales?|lang|strings|messages)/|(^|/)(en|vi)(\.[\w-]+)?\.(json|ya?ml|ts|js)$')),
    ('Content loaders', re.compile(r'(^|/)content/|loader|(^|/)data/')),
    ('Astro components', re.compile(r'\.astro$')),
    ('UI components', re.compile(r'\.(tsx|jsx|vue|svelte|dart)$')),
    ('Styles', re.compile(r'\.(css|scss|sass|less)$')),
    ('Images', re.compile(r'\.(png|jpe?g|webp|gif|svg)$', re.IGNORECASE)),
    ('Docs', re.compile(r'\.(md|mdx|txt)$')),
    ('Code', re.compile(r'')),
)
LISTED = 4  # files named per group; the rest are counted


def new_on_top(files):
    """The lines the change adds on top of its Base, grouped by what they are: [(what, lines added, files by lines added)]."""
    found = {}
    for file in files:
        if file['additions'] == 0:
            continue
        what = next(name for name, test in GROUPS if test.search(file['path']))
        found.setdefault(what, []).append(file)
    order = [name for name, _ in GROUPS]
    return [(what, sum(f['additions'] for f in found[what]), sorted(found[what], key=lambda f: -f['additions']))
            for what in sorted(found, key=order.index)]  # fmt: skip


def built_on_html(pr):
    """Built on top of <base> (owner, 2026-11-26): the work is built ON the ticket's Base, not an imitation of it. First the Reuse
    table (what the change carries verbatim from the Base), then what is new on top, grouped, then the Base and the build as one
    Base/Built slider per screen (the Base before, the build after), with the drift list under it."""
    reuse = pr.get('reuse') or {}
    found = pr.get('reference') or {}
    if not reuse.get('base') and not found.get('shots'):
        return ''
    parts = [f'<div class="built-on"><h3>Built on top of {e(base_name(pr))}</h3>', reuse_html(pr)]
    groups = new_on_top(pr.get('files') or [])
    if groups:
        rows = ''.join(
            f'<tr><td>{e(what)}</td><td class="num-add">+{lines}</td><td>{len(listed)}</td><td>'
            + ', '.join(f'<code>{e(f["path"])}</code> +{f["additions"]}' for f in listed[:LISTED])
            + (f' and {len(listed) - LISTED} more' if len(listed) > LISTED else '') + '</td></tr>'
            for what, lines, listed in groups
        )  # fmt: skip
        parts.append(
            '<div class="new-on-top"><h4>What is new on top</h4><table class="groups"><thead><tr><th>What</th><th>Lines</th>'
            f'<th>Files</th><th>Most added</th></tr></thead><tbody>{rows}</tbody></table></div>'
        )
    shots = found.get('shots') or []
    if shots:
        slides = ''.join(
            compare_html(s['name'], s['reference'], s['built'], k, ('Base', 'Built')) if s.get('built')
            else f'<div class="pair"><h4>{e(s["name"])}</h4><img src="{e(s["reference"])}" alt="{e(s["name"])}: base">'
                 f'<p class="verdict fix">No built screen captured for {e(s["name"])}</p></div>'
            for k, s in enumerate(shots)
        )  # fmt: skip
        drift = found.get('drift') or []
        still = [d for d in drift if d.get('status', 'open') == 'open']
        items = ''.join(
            f'<li class="{e(d.get("status", "open"))}">{e(d.get("where") or "screen")}'
            f'{" at " + e(d["width"]) if d.get("width") else ""}: {e(d["what"])}{" (fixed)" if d.get("status") == "fixed" else ""}</li>'
            for d in drift
        )
        head = f'Drift: {len(still)} open' if still else 'No open drift'
        listed = f'<ul class="drift">{items}</ul>' if items else ''
        parts.append(
            f'<div class="base-slider"><h4>The Base and the build</h4>{slides}<p class="verdict{" fix" if still else ""}">{e(head)}</p>{listed}</div>'
        )
    parts.append('</div>')
    return ''.join(parts)


def reuse_html(pr):
    """What the change carries verbatim from its Base: the Base, its files and lines kept, and a rewrite flagged unless the PR or
    the ticket says why."""
    found = pr.get('reuse') or {}
    bases = found.get('base') or []
    if not bases:
        return ''
    named = ', '.join(
        f'<code>{e(b.get("path") or b["value"])}</code>' + (' (copied in)' if b.get('where') == 'copied' else '') for b in bases
    )
    n = found.get('numbers') or {}
    parts = [f'<div class="reuse"><h4>Reuse</h4><p>Base: {named}</p>']
    if n.get('base_lines'):
        limit = found.get('max_rewrite', 0.5)
        parts.append(
            '<table><thead><tr><th>Base files</th><th>Base lines</th><th>Kept verbatim</th><th>Deleted or replaced</th><th>New lines</th></tr></thead><tbody>'
            f'<tr><td>{n.get("files", "")}</td><td>{n["base_lines"]}</td><td class="num-add">{n["kept"]} ({1 - n["share"]:.0%})</td>'
            f'<td class="num-del">{n["deleted"]} ({n["share"]:.0%})</td><td>{n.get("new", 0)}</td></tr></tbody></table>'
        )
        if n['share'] > limit:
            reason = found.get('rewrite_reason')
            said = f'Rewrite reason: {e(reason)}' if reason else 'No "Rewrite reason:" line: the review fails'
            parts.append(f'<p class="flag">Rewrites {n["share"]:.0%} of the Base, over {limit:.0%}. {said}</p>')
    elif n:
        parts.append(f'<p class="muted">The Base is a published artifact; {n.get("new", 0)} new lines.</p>')
    parts.append('</div>')
    return ''.join(parts)


def is_ui(pr):
    """A PR that changes rendered UI: it has captured screens (pairs). Only such a PR gets "Screens before and after" and the
    Now/After slider; a text-only PR (docs, AGENTS.md, config, code with no screen) gets its diff open instead (owner, 2026-11-26:
    "THIS IS ONLY FOR UI DIFF. FOR TEXT DIFF ... IT IS CALLED DIFF LIKE A PULL REQUEST DIFF")."""
    shots = (pr.get('reference') or {}).get('shots') or []
    return bool(pr.get('pairs')) or any(shot.get('built') for shot in shots)


def diff_html(pr, budget, opened):
    """The PR's diff like a pull request's: unified, red and green lines, line numbers, one block per file under its header. Open
    (every file open) for a text-only PR, right after its verdict; collapsed at the end of a UI PR. Returns (html, budget left)."""
    files = pr['files']
    adds, dels = sum(f['additions'] for f in files), sum(f['deletions'] for f in files)
    parts = [
        f'<details class="diffs" id="pr-{pr["number"]}-diff"{" open" if opened else ""}><summary>Diff: {len(files)} files, {counts(adds, dels)}</summary>'
    ]
    if files and adds == 0:
        rows = ''.join(
            f'<tr><td><code>{e(f["path"])}</code></td><td>{STATUS_WORD.get(f["status"]) or "lines removed"}</td><td>{counts(0, f["deletions"])}</td></tr>'
            for f in files
        )
        parts.append(
            f'<h3>Only removes</h3><table><thead><tr><th>File</th><th></th><th>Lines</th></tr></thead><tbody>{rows}</tbody></table>'
        )
    else:
        for file in files:
            block, used = file_block(file, budget, opened=opened)
            budget -= used
            parts.append(block)
    if not files:
        parts.append('<p class="muted">GitHub returned no diff for this PR.</p>')
    parts.append('</details>')
    return ''.join(parts), budget


def pr_section(index, pr, budget, stamped=False):
    files = pr['files']
    adds, dels = sum(f['additions'] for f in files), sum(f['deletions'] for f in files)
    ui = is_ui(pr)
    updated = '<span class="badge updated">updated</span>' if pr.get('updated') else ''
    head = '' if stamped else f' · head <code>{e(pr.get("head", "")[:12])}</code>'  # a stamped page names its head on the stamp line only
    parts = [
        f'<section id="pr-{pr["number"]}" data-change="{"ui" if ui else "text"}"><h2>{index}. <a href="{e(pr["url"])}">#{pr["number"]}</a> {e(pr.get("title", ""))}{updated}</h2>',
        f'<p class="muted">Ticket {e(pr.get("ref", ""))}{head} · {counts(adds, dels)} in {len(files)} files</p>',
        verdict(pr),
    ]
    if not ui:  # a text change is read as its diff, first and open, like a pull request
        diff, budget = diff_html(pr, budget, opened=True)
        parts.append(diff)
    parts += [findings_html(pr), graphs_html(pr), tables_html(pr), built_on_html(pr), pairs_html(pr) if ui else '']
    if (pr.get('summary') or '').strip():
        parts.append(f'<details><summary class="muted">What the builder said</summary><pre>{e(pr["summary"].strip())}</pre></details>')
    if ui:
        diff, budget = diff_html(pr, budget, opened=False)
        parts.append(diff)
    parts.append('</section>')
    return ''.join(parts), budget


MERMAID = 'https://cdn.jsdelivr.net/npm/mermaid@11.4.1/+esm'  # the version scripts/ship/review-page.mjs in the hackathon uses
ARCHIFY_MARKER = 'data-archify-graph="1"'
SLIDER_JS = (  # scripts/ship/review-page.mjs's slider script, as is
    "for (const compare of document.querySelectorAll('.compare')) {"
    "compare.nextElementSibling.querySelector('input').addEventListener('input', (event) => compare.style.setProperty('--at', event.target.value + '%'));"
    '}'
)


def live_script(zoom_js, mermaid=True, slider=False):
    """What the page runs: the Now/After slider (only with a slider), then Mermaid and the pan-and-zoom script the hackathon's review
    page inlines (scripts/ship/diagram-zoom.js), only with a graph archify did not draw."""
    if not (mermaid or slider):
        return ''
    drawn = (
        f"const {{ default: mermaid }} = await import('{MERMAID}');"
        "const dark = matchMedia('(prefers-color-scheme: dark)').matches;"
        "mermaid.initialize({ startOnLoad: false, theme: dark ? 'dark' : 'default' });"
        "await mermaid.run({ querySelector: 'pre.mermaid', suppressErrors: true }).catch(() => {});"
        f'{zoom_js or ""}'
        "if (typeof zoomDiagrams === 'function') zoomDiagrams(document);"
    ) if mermaid else ''  # fmt: skip
    return f'<script type="module">{SLIDER_JS if slider else ""}{drawn}</script>'


PAIR_END = re.compile(r'<p class="verdict|<h3|<details|</section|<div class="new-on-top"|<div class="base-slider"')


def missing_sliders(page):
    """The screens a page shows with both a before and an after image but no slider between them (owner, 2026-11-26: every
    screen with both gets the Now/After slider). render() refuses to build such a page."""
    missing = []
    for block in page.split('<div class="pair">')[1:]:
        end = PAIR_END.search(block)
        block = block[: end.start()] if end else block
        if len(re.findall(r'<img\b', block)) >= 2 and 'type="range"' not in block:
            name = re.search(r'<h4>(.*?)</h4>|alt="([^":]*)', block)
            missing.append(html.unescape(name.group(1) or name.group(2)) if name else '(unnamed)')
    return missing


SECTION = re.compile(
    r'<section id="pr-(\d+)" data-change="(ui|text)">(.*?)(?=<section id="pr-|<section id="in-place"|</main>|$)', re.DOTALL
)


def shape_problems(page):
    """What a page gets wrong for the kind of its change (owner, 2026-11-26): a UI PR's section with no Now/After slider, and a
    text-only PR's section whose diff is not open or that shows screens before and after. A page drawn before the sections were
    marked has nothing to check here; missing_sliders still holds for it."""
    problems = []
    for number, kind, body in SECTION.findall(page or ''):
        if kind == 'ui' and 'type="range"' not in body:
            problems.append(f'#{number} changes UI but shows no before/after slider')
        if kind == 'text' and f'<details class="diffs" id="pr-{number}-diff" open>' not in body:
            problems.append(f'#{number} is a text change but its diff is not open')
        if kind == 'text' and 'class="pairs"' in body:
            problems.append(f'#{number} is a text change but shows screens before and after')
    return problems


class MissingSlider(ValueError):
    """A review page that shows a before and an after with no slider, or a UI change with none."""


def unchanged_html(unchanged):
    if not unchanged:
        return ''
    items = ''.join(f'<li><strong>{e(u["ref"])}</strong><pre>{e((u.get("summary") or "").strip())}</pre></li>' for u in unchanged)
    return f'<section id="in-place"><h2>Already in place, no change made</h2><ul>{items}</ul></section>'


def render(batch_id, map_ref, prs, unchanged=(), zoom_js='', title=None, lead=None, comments='', stamp=None):
    """The page of a batch. With `title` (the page of ONE PR, owner 2026-11-26): that heading and `lead` under it, and no table of
    contents or batch system view. `comments` is the Comment control (pane/page_comments.py widget), added at the end. With `stamp`
    ({'patch', 'inputs', 'head'}, see build_once) the page carries the key it was built from and names its head on one line only, so a
    reuse rewrites that line and nothing else."""
    single = title is not None
    prs = [dict(pr, files=parse_diff(pr.get('diff'))) for pr in prs]
    toc = ''.join(
        f'<li><a href="#pr-{pr["number"]}">#{pr["number"]} {e(pr.get("title", ""))}</a> {counts(sum(f["additions"] for f in pr["files"]), sum(f["deletions"] for f in pr["files"]))}'
        f'{" <span class=badge>Conflicts with main</span>" if pr.get("conflicts") else ""}'
        f'{" <span class=badge>updated</span>" if pr.get("updated") else ""}</li>'
        for pr in prs
    )
    budget, sections = PAGE_LINES, []
    for index, pr in enumerate(prs, 1):
        section, budget = pr_section(index, pr, budget, stamped=stamp is not None)
        sections.append(section)
    title = title or (f'Batch {batch_id}: {len(prs)} PRs' if prs else f'Batch {batch_id}')
    lead = (
        e(lead)
        if lead is not None
        else (f'Map {e(map_ref)}. ' if map_ref else '') + 'Each PR merges only at the head shown here. Decide each one on the card.'
    )
    mermaid = any(not g.get('animated') and not g.get('not_drawn') for pr in prs for g in pr.get('graphs') or []) or any(
        (pr.get('statechart') or {}).get('chart')
        and not (pr.get('statechart') or {}).get('animated')
        and not (pr.get('statechart') or {}).get('not_drawn')
        for pr in prs
    )
    body = ''.join(sections)
    live = live_script(zoom_js, mermaid=mermaid, slider='class="compare"' in body)
    system = system_view(prs) if prs and not single else ''
    nav = '' if single else f'<nav><ol>{toc}</ol></nav>'
    missing = missing_sliders(body)
    if missing:
        raise MissingSlider(f'screens with a before and an after but no slider: {", ".join(missing)}')
    wrong = shape_problems(body)
    if wrong:
        raise MissingSlider('; '.join(wrong))
    key = f'<meta name="review-key" content="patch={e(stamp["patch"])} inputs={e(stamp["inputs"])}">' if stamp else ''
    shows = sha_line(stamp['head']) if stamp else ''
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
        f'{key}<title>{e(title)}</title><style>{STYLE}</style></head><body><main>'
        f'<h1>{e(title)}</h1><p class="muted">{lead}</p>{shows}'
        f'{nav}{system}{body}{unchanged_html(unchanged)}</main>{live}{comments}</body></html>\n'
    )


# Built once per diff (token retro 2) ---------------------------------------------------------------------------------------------
# A page is keyed by the patch-id of its diff and a hash of what it was drawn from, never by its commit: a rebase or a CI-only commit
# that leaves the diff alone keeps the key, so the page is reused and only its sha line is rewritten (the patch-id stays in the stamp).

KEY = re.compile(r'<meta name="review-key" content="patch=([0-9a-f]*) inputs=([0-9a-f]*)">')
SHA_LINE = re.compile(r'<p class="shows" data-head="([0-9a-f]*)">.*?</p>')
INPUT_FILES = ('review.md', 'graphs.json', 'system.md', 'screens.yaml', 'base.json', 'drift.json')
INPUT_FOLDERS = ('pairs', 'reference', 'built')


def sha_line(head):
    """The one line of a page that names the commit it shows; reuse rewrites only this."""
    return f'<p class="shows" data-head="{e(head)}">This page shows head <code>{e(head[:12])}</code>; the PR merges only at that head.</p>'


def patch_id(diff):
    """git patch-id of a diff (--verbatim: line numbers and index lines do not count, whitespace does); '' for no diff."""
    if not (diff or '').strip():
        return ''
    done = subprocess.run(['git', 'patch-id', '--verbatim'], input=diff, capture_output=True, text=True, check=False)
    found = done.stdout.split()
    return found[0] if done.returncode == 0 and found else hashlib.sha256(diff.encode()).hexdigest()


def inputs_hash(folder, extra=None):
    """sha256 of what a page is drawn from besides its diff: review.md, system.md, screens.yaml, the Base record and drift list, every
    captured image (pairs/, reference/, built/), and `extra` (the review text, summary, base reference and other fields of the entry)."""
    digest = hashlib.sha256()
    folder = Path(folder) if folder else None
    names = list(INPUT_FILES)
    for sub in INPUT_FOLDERS:
        if folder and (folder / sub).is_dir():
            names += sorted(f'{sub}/{p.name}' for p in (folder / sub).iterdir() if p.is_file())
    for name in names:
        path = folder / name if folder else None
        if path and path.is_file():
            digest.update(name.encode() + b'\0' + path.read_bytes() + b'\0')
    digest.update(json.dumps(extra or {}, sort_keys=True, default=str).encode())
    return digest.hexdigest()


def stamp_of(page):
    """{'patch', 'inputs', 'head'} of a page build_once wrote, None for any other page."""
    key, line = KEY.search(page or ''), SHA_LINE.search(page or '')
    return {'patch': key.group(1), 'inputs': key.group(2), 'head': line.group(1)} if key and line else None


def problem(page, head=None):
    """Why a stamped page must not be shown (no stamp, another head, a before and an after with no slider), or None: the --verify
    of this builder, and it holds for a reused page as for a fresh one."""
    found = stamp_of(page)
    if not found:
        return 'the page has no review-key stamp, so build_once did not write it'
    if head and found['head'] != head:
        return f'the page shows head {found["head"][:12]}, not {head[:12]}'
    missing = missing_sliders(page)
    if missing:
        return f'screens with a before and an after but no slider: {", ".join(missing)}'
    wrong = shape_problems(page)
    return '; '.join(wrong) if wrong else None


def build_once(out, entry, folder, head, draw, extra=None):
    """The page at `out` for `entry` (its diff) and the assets in `folder`: reused when a page there has the same patch-id and inputs
    hash, with only its sha line rewritten to `head`; else drawn with `draw(stamp)` (render with that stamp) and written. Returns
    {'page', 'reused', 'patch', 'inputs'}."""
    out = Path(out)
    stamp = {'patch': patch_id(entry.get('diff')), 'inputs': inputs_hash(folder, extra), 'head': head}
    old = out.read_text(encoding='utf-8') if out.is_file() else ''
    found = stamp_of(old)
    reused = bool(found) and (found['patch'], found['inputs']) == (stamp['patch'], stamp['inputs']) and not missing_sliders(old)
    reused = reused and not shape_problems(old)
    page = SHA_LINE.sub(lambda _: sha_line(head), old, count=1) if reused else draw(stamp)
    out.write_text(page, encoding='utf-8')
    return {'page': str(out), 'reused': reused, 'patch': stamp['patch'], 'inputs': stamp['inputs']}
