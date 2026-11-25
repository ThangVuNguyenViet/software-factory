"""Self-contained HTML renderer for specs (`spec.md` -> `spec.html`) and research/ADR markdown (`research.html`).

Zero JavaScript, zero external network assets, dark/light CSS matching `pane/batch_page.py`, multi-language syntax
highlighting for fenced code blocks (`ts`, `tsx`, `dart`, `py`, `yaml`, `sql`, `go`, `rs`, `sh`, `json`, etc.), crisp
monospace `<pre class="diagram">` for `mdxcn` / ASCII diagrams, prominent `## Interfaces & Seams` placement near the
top, and collapsible long sections so there is never a wall of plain text. Parses on Python 3.9.
"""

import html
import re

STYLE = """
:root{--bg:#fff;--text:#1f2328;--muted:#59636e;--line:#d1d9e0;--code:#f6f8fa;--feat:#f0f7ff;--featline:#54aeff;
--warn:#9a6700;--warnbg:#fff8c5;--kw:#8250df;--str:#0a3069;--com:#6e7781;--num:#0550ae;--type:#953800;--tag:#0969da}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--text:#e6edf3;--muted:#9198a1;--line:#3d444d;--code:#161b22;
--feat:#111d2e;--featline:#388bfd;--warn:#d29922;--warnbg:#2e2a1a;--kw:#d2a8ff;--str:#a5d6ff;--com:#8b949e;--num:#79c0ff;
--type:#ffa657;--tag:#58a6ff}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI",system-ui,sans-serif}
main{max-width:1040px;margin:0 auto;padding:24px 18px 56px}
h1{font-size:23px;margin:0 0 6px}h2{font-size:18px;margin:0 0 10px}h3{font-size:15px;margin:16px 0 6px}
h4{font-size:14px;margin:12px 0 4px}.muted{color:var(--muted)}a{color:var(--tag);text-decoration:none}a:hover{text-decoration:underline}
p{margin:8px 0}ul,ol{margin:6px 0;padding-left:22px}li{margin:3px 0}
nav{margin:14px 0 20px;padding:10px 14px;background:var(--code);border:1px solid var(--line);border-radius:8px}
nav ol{margin:4px 0;padding-left:20px}
section.featured{margin:18px 0 24px;padding:16px 18px;background:var(--feat);border:1px solid var(--featline);border-radius:10px}
section.featured>h2{margin-top:0}
details.sec{border:1px solid var(--line);border-radius:8px;margin:12px 0;background:var(--bg)}
details.sec>summary{cursor:pointer;padding:10px 14px;background:var(--code);font-weight:600;font-size:15px;border-radius:8px}
details.sec[open]>summary{border-bottom:1px solid var(--line);border-radius:8px 8px 0 0}
details.sec>.sec-body{padding:12px 16px}
.callout{margin:14px 0;padding:10px 14px;border-radius:8px;background:var(--warnbg);border:1px solid var(--warn)}
.callout strong{color:var(--warn)}
.code-wrap{margin:10px 0;border:1px solid var(--line);border-radius:8px;overflow:hidden;background:var(--code)}
.code-head{padding:4px 10px;border-bottom:1px solid var(--line);font:11.5px/1.3 ui-monospace,SFMono-Regular,Menlo,monospace;color:var(--muted);text-transform:lowercase}
pre.code,pre.diagram{margin:0;padding:10px 12px;overflow-x:auto;font:12.5px/1.48 ui-monospace,SFMono-Regular,Menlo,monospace}
pre.diagram{margin:10px 0;border:1px solid var(--line);border-radius:8px;background:var(--code);line-height:1.35}
code.inline{padding:1px 5px;border-radius:4px;background:var(--code);border:1px solid var(--line);font:12.5px ui-monospace,SFMono-Regular,Menlo,monospace}
blockquote{margin:10px 0;padding:4px 12px;border-left:3px solid var(--line);color:var(--muted)}
table{border-collapse:collapse;width:100%;margin:10px 0}
th,td{text-align:left;padding:6px 10px;border:1px solid var(--line);vertical-align:top}
th{background:var(--code);font-size:12.5px;color:var(--muted)}
hr{border:0;border-top:1px solid var(--line);margin:16px 0}
.tok-kw{color:var(--kw);font-weight:600}.tok-str{color:var(--str)}.tok-com{color:var(--com);font-style:italic}
.tok-num{color:var(--num)}.tok-type{color:var(--type)}
"""

KEYWORDS = {
    'abstract', 'and', 'as', 'async', 'await', 'bool', 'boolean', 'break', 'case', 'catch', 'chan', 'class', 'const',
    'continue', 'crate', 'def', 'default', 'defer', 'del', 'do', 'dyn', 'elif', 'else', 'enum', 'except', 'export',
    'extends', 'external', 'factory', 'false', 'False', 'final', 'finally', 'fn', 'for', 'from', 'func', 'function',
    'get', 'go', 'if', 'impl', 'implements', 'import', 'in', 'interface', 'is', 'keyof', 'lambda', 'late', 'let',
    'loop', 'match', 'mixin', 'mod', 'mut', 'namespace', 'new', 'None', 'not', 'null', 'number', 'object', 'of', 'or',
    'override', 'package', 'pass', 'private', 'protected', 'pub', 'public', 'raise', 'readonly', 'record', 'ref',
    'required', 'return', 'sealed', 'select', 'self', 'Self', 'set', 'static', 'str', 'string', 'struct', 'super',
    'switch', 'this', 'throw', 'trait', 'true', 'True', 'try', 'type', 'typedef', 'typeof', 'undefined', 'unsafe',
    'use', 'using', 'var', 'void', 'where', 'while', 'with', 'yield',
    # shell
    'fi', 'then', 'esac', 'local', 'echo', 'exit',
    # SQL
    'SELECT', 'FROM', 'WHERE', 'INSERT', 'INTO', 'VALUES', 'UPDATE', 'SET', 'DELETE', 'CREATE', 'TABLE', 'ALTER',
    'INDEX', 'PRIMARY', 'KEY', 'FOREIGN', 'REFERENCES', 'NOT', 'NULL', 'UNIQUE', 'DEFAULT', 'JOIN', 'LEFT', 'RIGHT',
    'INNER', 'ON', 'AND', 'OR', 'ORDER', 'BY', 'GROUP', 'HAVING', 'LIMIT', 'AS', 'EXISTS', 'TEXT', 'INTEGER',
    'BOOLEAN', 'TIMESTAMP', 'TIMESTAMPTZ', 'JSONB', 'UUID', 'BIGINT',
}  # fmt: skip

HASH_LANGS = {'py', 'python', 'yaml', 'yml', 'sh', 'bash', 'zsh', 'toml', 'rb', 'ruby', 'dockerfile', 'makefile'}
SLASH_LANGS = {
    'ts', 'tsx', 'js', 'jsx', 'mjs', 'cjs', 'dart', 'go', 'rs', 'rust', 'swift', 'kt', 'kotlin', 'java', 'c', 'cpp',
    'h', 'hpp', 'cs', 'css', 'scss', 'jsonc',
}  # fmt: skip
DASH_LANGS = {'sql', 'postgres', 'postgresql', 'sqlite'}
DIAGRAM_LANGS = {'', 'text', 'txt', 'ascii', 'diagram', 'mdxcn', 'art'}
BOX_CHARS = set('┌┐└┘│─├┤┬┴┼╭╮╰╯╔╗╚╝║═')

TOKEN = re.compile(
    r'(?P<str>"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`)'
    r'|(?P<com>(?:#|//|--).*$)'
    r'|(?P<num>\b0[xX][0-9a-fA-F_]+\b|\b\d[\d_.]*\b)'
    r'|(?P<word>\b[A-Za-z_][A-Za-z0-9_]*\b)'
)

YAML_KEY = re.compile(r'^(\s*(?:-\s+)?)([A-Za-z0-9_.-]+)(\s*:)(.*)$')
ISSUE_URL = re.compile(r'https://github\.com/[\w.-]+/[\w.-]+/(?:issues|pull)/\d+')


def e(text):
    return html.escape(str(text), quote=True)


def slug(text):
    cleaned = re.sub(r'[^a-z0-9]+', '-', str(text).lower()).strip('-')
    return cleaned or 'section'


def is_diagram(code, lang):
    norm = (lang or '').strip().lower()
    if norm in ('mdxcn', 'ascii', 'diagram'):
        return True
    if norm in DIAGRAM_LANGS and any(ch in BOX_CHARS for ch in code):
        return True
    if norm in ('', 'text', 'txt'):
        if re.search(r'\+[-=]{2,}\+', code):
            return True
        if '[ ' in code and ' ]' in code and ('+' in code or '|' in code or '-' in code):
            return True
    return False


def highlight_line(line, lang):
    norm = (lang or '').strip().lower()
    if norm in ('yaml', 'yml'):
        m = YAML_KEY.match(line)
        if m:
            lead, key, colon, rest = m.groups()
            return f'{e(lead)}<span class="tok-kw">{e(key)}</span>{e(colon)}{highlight_tokens(rest, norm)}'
    return highlight_tokens(line, norm)


def highlight_tokens(line, norm):
    out, last = [], 0
    for found in TOKEN.finditer(line):
        kind = found.lastgroup
        text = found.group(0)
        if kind == 'com':
            if text.startswith('#') and norm not in HASH_LANGS:
                continue
            if text.startswith('//') and norm not in SLASH_LANGS:
                continue
            if text.startswith('--') and norm not in DASH_LANGS:
                continue
        elif kind == 'word':
            if text in KEYWORDS or (norm in DASH_LANGS and text.upper() in KEYWORDS):
                kind = 'kw'
            elif text[0].isupper() and not text.isupper() and norm not in ('sh', 'bash', 'json'):
                kind = 'type'
            else:
                continue
        out.append(e(line[last : found.start()]))
        out.append(f'<span class="tok-{kind}">{e(text)}</span>')
        last = found.end()
    out.append(e(line[last:]))
    return ''.join(out)


def highlight_code(code, lang):
    if (lang or '').strip().lower() in ('md', 'markdown', 'plain', 'text', 'txt'):
        return e(code)
    return '\n'.join(highlight_line(line, lang) for line in code.splitlines())


def render_inline(text):
    """Render inline markdown: code spans, links, bold, italic."""
    parts = []
    pos = 0
    pattern = re.compile(r'(`[^`]+`|\[[^\]]+\]\([^)]+\)|\*\*[^*]+\*\*|\*[^*]+\*)')
    for m in pattern.finditer(text):
        parts.append(e(text[pos : m.start()]))
        tok = m.group(0)
        if tok.startswith('`'):
            parts.append(f'<code class="inline">{e(tok[1:-1])}</code>')
        elif tok.startswith('['):
            link = re.match(r'^\[([^\]]+)\]\(([^)]+)\)$', tok)
            if link:
                label, href = link.group(1), link.group(2).strip()
                if href.startswith(('http://', 'https://', '#', '/')) or ':' not in href.split('/')[0]:
                    parts.append(f'<a href="{e(href)}">{e(label)}</a>')
                else:
                    parts.append(e(label))
            else:
                parts.append(e(tok))
        elif tok.startswith('**'):
            parts.append(f'<strong>{e(tok[2:-2])}</strong>')
        elif tok.startswith('*'):
            parts.append(f'<em>{e(tok[1:-1])}</em>')
        pos = m.end()
    parts.append(e(text[pos:]))
    return ''.join(parts)


def render_blocks(lines):
    """Render a list of markdown lines (inside a section) into HTML."""
    out = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        fence = re.match(r'^(`{3,}|~{3,})\s*(.*)$', stripped)
        if fence:
            marker, lang = fence.group(1), fence.group(2).strip().split()[0] if fence.group(2).strip() else ''
            ch = marker[0]
            code_lines = []
            i += 1
            while i < n and not re.match(rf'^{re.escape(ch)}{{{len(marker)},}}\s*$', lines[i].strip()):
                code_lines.append(lines[i])
                i += 1
            i += 1
            code = '\n'.join(code_lines)
            if is_diagram(code, lang):
                out.append(f'<pre class="diagram">{e(code)}</pre>')
            else:
                head = f'<div class="code-head">{e(lang)}</div>' if lang else ''
                out.append(f'<div class="code-wrap">{head}<pre class="code"><code>{highlight_code(code, lang)}</code></pre></div>')
            continue

        # Subheading (# through ###### inside section/subdoc)
        heading = re.match(r'^(#{1,6})\s+(.*)$', stripped)
        if heading:
            level = max(2, len(heading.group(1)))
            out.append(f'<h{level}>{render_inline(heading.group(2).strip())}</h{level}>')
            i += 1
            continue

        # Horizontal rule
        if re.match(r'^(-{3,}|\*{3,}|_{3,})$', stripped):
            out.append('<hr>')
            i += 1
            continue

        # Blockquote
        if stripped.startswith('>'):
            quote_lines = []
            while i < n and lines[i].strip().startswith('>'):
                quote_lines.append(re.sub(r'^>\s?', '', lines[i].strip()))
                i += 1
            out.append(f'<blockquote><p>{"<br>".join(render_inline(q) for q in quote_lines)}</p></blockquote>')
            continue

        # Markdown table
        if '|' in stripped and i + 1 < n and re.match(r'^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$', lines[i + 1].strip()):
            headers = [c.strip() for c in stripped.strip('|').split('|')]
            i += 2
            rows = []
            while i < n and '|' in lines[i] and lines[i].strip():
                rows.append([c.strip() for c in lines[i].strip().strip('|').split('|')])
                i += 1
            th = ''.join(f'<th>{render_inline(h)}</th>' for h in headers)
            tb = ''.join('<tr>' + ''.join(f'<td>{render_inline(c)}</td>' for c in r) + '</tr>' for r in rows)
            out.append(f'<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>')
            continue

        # List (ul / ol)
        list_m = re.match(r'^(\s*)(?:[-*+]|(\d+)[.)])\s+(.*)$', line)
        if list_m:
            ordered = list_m.group(2) is not None
            tag = 'ol' if ordered else 'ul'
            items = []
            while i < n:
                lm = re.match(r'^(\s*)(?:[-*+]|(\d+)[.)])\s+(.*)$', lines[i])
                if not lm or (lm.group(2) is not None) != ordered:
                    break
                item_parts = [lm.group(3).strip()]
                i += 1
                while i < n and lines[i].startswith('  ') and not re.match(r'^(\s*)(?:[-*+]|(\d+)[.)])\s+', lines[i]):
                    if lines[i].strip():
                        item_parts.append(lines[i].strip())
                    i += 1
                items.append(f'<li>{render_inline(" ".join(item_parts))}</li>')
            out.append(f'<{tag}>{"".join(items)}</{tag}>')
            continue

        # Paragraph
        para = []
        while i < n:
            cur = lines[i].strip()
            if (
                not cur
                or cur.startswith(('```', '~~~', '>'))
                or re.match(r'^#{1,6}\s', cur)
                or re.match(r'^(-{3,}|\*{3,}|_{3,})$', cur)
                or re.match(r'^(?:[-*+]|\d+[.)])\s+', cur)
            ):
                break
            para.append(cur)
            i += 1
        if para:
            out.append(f'<p>{render_inline(" ".join(para))}</p>')
        else:
            out.append(f'<p>{render_inline(stripped)}</p>')
            i += 1
    return '\n'.join(out)


def split_sections(md_text):
    """Split markdown into (doc_title, intro_lines, [(heading, lines), ...])."""
    lines = (md_text or '').splitlines()
    doc_title = ''
    intro = []
    sections = []
    cur_heading = None
    cur_lines = []
    in_fence = False
    fence_ch = ''

    for line in lines:
        stripped = line.strip()
        if in_fence:
            if stripped.startswith(fence_ch * 3):
                in_fence = False
            if cur_heading is None:
                intro.append(line)
            else:
                cur_lines.append(line)
            continue
        if stripped.startswith(('```', '~~~')):
            in_fence = True
            fence_ch = stripped[0]
            if cur_heading is None:
                intro.append(line)
            else:
                cur_lines.append(line)
            continue

        h1 = re.match(r'^#\s+(.+)$', line)
        if h1 and not doc_title and cur_heading is None:
            doc_title = h1.group(1).strip()
            continue

        h2 = re.match(r'^##\s+(.+)$', line)
        if h2:
            if cur_heading is not None:
                sections.append((cur_heading, cur_lines))
            cur_heading = h2.group(1).strip()
            cur_lines = []
            continue

        if cur_heading is None:
            intro.append(line)
        else:
            cur_lines.append(line)

    if cur_heading is not None:
        sections.append((cur_heading, cur_lines))
    return doc_title, intro, sections


def is_interfaces_section(heading):
    norm = re.sub(r'[^a-z0-9]+', ' ', heading.lower()).strip()
    return norm in ('interfaces seams', 'interfaces and seams')


def default_open(heading, lines):
    norm = heading.lower()
    if any(word in norm for word in ('user stor', 'further note', 'appendix', 'raw')):
        return False
    non_empty = sum(1 for ln in lines if ln.strip())
    return non_empty <= 22


def extract_title(md_text, default='Spec & Interfaces'):
    doc_title, _, _ = split_sections(md_text)
    return doc_title or default


def extract_issue_url(md_text):
    found = ISSUE_URL.search(md_text or '')
    return found.group(0) if found else ''


def render(md_text, title=None, subtitle='', feedback_md=''):
    """Render a spec (or general markdown) into self-contained syntax-highlighted HTML."""
    doc_title, intro, sections = split_sections(md_text)
    page_title = title or doc_title or 'Spec & Interfaces'

    # Put ## Interfaces & Seams first if present
    featured = [s for s in sections if is_interfaces_section(s[0])]
    rest = [s for s in sections if not is_interfaces_section(s[0])]
    ordered = featured + rest

    toc_items = []
    body_parts = []
    if any(ln.strip() for ln in intro):
        body_parts.append(f'<div class="intro">{render_blocks(intro)}</div>')

    if (feedback_md or '').strip():
        body_parts.append(f'<div class="callout"><strong>Revision notes addressed</strong>{render_blocks(feedback_md.splitlines())}</div>')

    for idx, (heading, sec_lines) in enumerate(ordered):
        sec_id = f'{slug(heading)}-{idx}'
        toc_items.append(f'<li><a href="#{e(sec_id)}">{e(heading)}</a></li>')
        rendered = render_blocks(sec_lines)
        if is_interfaces_section(heading):
            body_parts.append(f'<section id="{e(sec_id)}" class="featured"><h2>{e(heading)}</h2>{rendered}</section>')
        else:
            opened = ' open' if default_open(heading, sec_lines) else ''
            body_parts.append(
                f'<details class="sec" id="{e(sec_id)}"{opened}><summary>{e(heading)}</summary>'
                f'<div class="sec-body">{rendered}</div></details>'
            )

    if not ordered and not body_parts:
        body_parts.append(f'<p class="muted">No content.</p>')

    toc = f'<nav aria-label="Sections"><ol>{"".join(toc_items)}</ol></nav>' if toc_items else ''
    sub = f'<p class="muted">{e(subtitle)}</p>' if subtitle else ''
    return (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f'<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<title>{e(page_title)}</title><style>{STYLE}</style></head>'
        f'<body><main><h1>{e(page_title)}</h1>{sub}{toc}{"".join(body_parts)}</main></body></html>\n'
    )


def render_research(docs, title='Research Findings', subtitle=''):
    """Render one or more research / ADR markdown documents into self-contained HTML."""
    combined = []
    for label, text in docs:
        content = (text or '').strip()
        if not content:
            continue
        if len(docs) > 1:
            combined.append(f'## {label}\n\n{content}')
        else:
            combined.append(content)
    return render('\n\n'.join(combined), title=title, subtitle=subtitle)
