#!/usr/bin/env python3
"""Draws the owner's page: each studied reference as its screenshot, source link, what we take and what we avoid, then the
direction. It is written beside references.json, which the worker gate exempts, so drawing it needs no research first.

stdin:  {"state": {"folder": str, "topic": str, "references_file": str, "direction": str}}
stdout: {"page": str}
Screenshots are linked relative to the page, so it still shows them once committed with its shots/ folder.
"""

import html
import json
from pathlib import Path

from common import finish, state

current = state()
folder = Path(current['folder'])
data = json.loads(Path(current['references_file']).read_text())
cards = []
for ref in data['references']:
    shot = ref['screenshot']
    cards.append(
        f'<figure><img src="{html.escape(shot)}" alt=""><figcaption><a href="{html.escape(ref["url"])}">'
        f'{html.escape(ref.get("name") or ref["url"])}</a><p><b>Take</b> {html.escape(ref["takeaway"])}</p>'
        f'<p><b>Avoid</b> {html.escape(ref["avoid"])}</p></figcaption></figure>'
    )
page = folder / 'references.html'
page.write_text(
    '<!doctype html><meta charset="utf-8"><title>References</title><style>'
    'body{font-family:var(--font-sans,system-ui);color:var(--foreground,#111);background:var(--background,#fff);margin:0}'
    'h1{font-size:20px;margin:0 0 4px}section{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:16px}'
    'figure{margin:0;border:1px solid var(--border,#ddd);border-radius:var(--radius,8px);overflow:hidden}'
    'img{width:100%;display:block;aspect-ratio:16/10;object-fit:cover;object-position:top}figcaption{padding:8px 12px;font-size:14px}'
    'a{color:var(--link,#06c)}p{margin:4px 0}.direction{margin:16px 0;padding:12px;border-left:3px solid var(--primary,#333)}'
    f'</style><h1>{html.escape(data["topic"])}: the references</h1><section>{"".join(cards)}</section>'
    f'<div class="direction"><b>Direction</b><p>{html.escape(current["direction"])}</p></div>\n'
)
finish(page=str(page))
