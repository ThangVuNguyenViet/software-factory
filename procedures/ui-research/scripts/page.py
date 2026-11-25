#!/usr/bin/env python3
"""Draws the owner's UI references review page: each reference's desktop and phone screenshots, its site name and link and what we
take from it, labelled product screen or docs page, product screens first, then best fit to the product's style. Few words, mostly
screenshots. A read-only page: it holds no script and no capability, and the owner's verdicts are given on Pane Approvals cards
(ask_verdicts.py), never on the page. A reference that already has a verdict shows it. It is written beside references.json, which the
worker gate exempts, so drawing it needs no research first.

stdin:  {"state": {"folder": str, "topic": str, "references_file": str, "direction": str}}
stdout: {"page": str, "files": {published path: source path}}

The step that asks opens the page beside the run in Pane (runpane panels open) and attaches it to the ticket's to-do.
Screenshots are linked relative to the page, so it still shows them once committed with its shots/ folder.
"""

import html
import json
from pathlib import Path

from common import finish, reference_id, screen_kind, state

STYLE = """
:root{--bg:#f7f6f3;--card:#fff;--ink:#16161a;--muted:#6b6b73;--line:#e3e1dc;--good:#1f7a3a;--bad:#b3261e;--neutral:#6b6b73;--accent:#16161a}
@media (prefers-color-scheme:dark){:root:not([data-theme="light"]){--bg:#121214;--card:#1c1c20;--ink:#f1f0ec;--muted:#a3a3ad;
--line:#2e2e34;--good:#5cc97a;--bad:#f2817a;--neutral:#a3a3ad;--accent:#f1f0ec}}
:root[data-theme="dark"]{--bg:#121214;--card:#1c1c20;--ink:#f1f0ec;--muted:#a3a3ad;--line:#2e2e34;--good:#5cc97a;--bad:#f2817a;
--neutral:#a3a3ad;--accent:#f1f0ec}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,-apple-system,sans-serif}
header{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line);padding:12px 16px;display:flex;
flex-wrap:wrap;gap:8px 16px;align-items:baseline}
h1{font-size:18px;margin:0}.tally{color:var(--muted);font-variant-numeric:tabular-nums}.tally b{color:var(--ink)}
main{max-width:1200px;margin:0 auto;padding:16px;display:grid;gap:16px}
article{background:var(--card);border:1px solid var(--line);border-radius:10px;overflow:hidden}
article[data-verdict="good"]{border-color:var(--good)}article[data-verdict="bad"]{border-color:var(--bad);opacity:.75}
.shots{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,170px);align-items:start;gap:8px;padding:8px;background:var(--line)}
.shots img{width:100%;display:block;border-radius:6px;background:var(--card);object-fit:cover;object-position:top}
.desk{aspect-ratio:16/10}.phone{aspect-ratio:390/844}.nophone{display:grid;place-items:center;color:var(--muted);font-size:13px}
.meta{padding:10px 12px;display:grid;gap:6px}.name{display:flex;gap:8px;align-items:baseline;flex-wrap:wrap}
.name a{color:var(--ink);font-weight:600}.fit{font-size:12px;color:var(--muted)}.take{margin:0}
.kind{font-size:12px;padding:1px 8px;border-radius:999px;border:1px solid var(--line);color:var(--muted)}
.kind.docs{border-color:var(--bad);color:var(--bad)}
.given{font-size:13px;font-weight:600}.given.good{color:var(--good)}.given.bad{color:var(--bad)}.given.neutral{color:var(--neutral)}
.note{margin:0;color:var(--muted);font-size:13px}
.direction{border-left:3px solid var(--accent);padding:4px 12px;color:var(--muted)}
@media (max-width:560px){.shots{grid-template-columns:minmax(0,1fr) minmax(0,110px)}}
"""


def esc(text):
    return html.escape(str(text or ''), quote=True)


def card(ref):
    phone = ref.get('phone')
    phone_html = (
        f'<img class="phone" src="{esc(phone)}" alt="" loading="lazy">' if phone else '<div class="phone nophone">no phone shot</div>'
    )
    fit = f'<span class="fit">fit {esc(ref["fit"])}</span>' if ref.get('fit') not in (None, '') else ''
    kind = ref.get('kind') or screen_kind(ref)
    label = f'<span class="kind {kind}">{"product screen" if kind == "product" else "docs page, not a product screen"}</span>'
    verdict = ref.get('verdict')
    given = f'<span class="given {esc(verdict)}">{esc(verdict)}</span>' if verdict else ''
    note = f'<p class="note">{esc(ref["note"])}</p>' if ref.get('note') else ''
    return (
        f'<article data-id="{esc(reference_id(ref))}" data-verdict="{esc(ref.get("verdict"))}">'
        f'<div class="shots"><img class="desk" src="{esc(ref["screenshot"])}" alt="" loading="lazy">{phone_html}</div>'
        f'<div class="meta"><div class="name"><a href="{esc(ref["url"])}" target="_blank" rel="noopener">{esc(ref.get("name") or ref["url"])}</a>'
        f'{label}{fit}{given}</div><p class="take">{esc(ref["takeaway"])}</p>{note}</div></article>'
    )


def order(ref):
    """Product screens before docs pages, then the closest fit first."""
    try:
        fit = float(ref.get('fit'))
    except (TypeError, ValueError):
        fit = float('inf')
    return ((ref.get('kind') or screen_kind(ref)) == 'docs', fit)


current = state()
folder = Path(current['folder'])
data = json.loads(Path(current['references_file']).read_text())
references = sorted(data['references'], key=order)
files = {}
for ref in references:
    for key in ('screenshot', 'phone'):
        if ref.get(key):
            files[ref[key]] = str(folder / ref[key])
page = folder / 'references.html'
page.write_text(
    f'<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
    f'<title>{esc(data["topic"])} references</title><style>{STYLE}</style>'
    f'<header><h1>{esc(data["topic"])}</h1><span class="tally">{len(references)} references</span></header>'
    f'<main>{"".join(card(ref) for ref in references)}'
    f'<p class="direction">{esc(current["direction"])}</p></main>\n'
)
finish(page=str(page), files=files)
