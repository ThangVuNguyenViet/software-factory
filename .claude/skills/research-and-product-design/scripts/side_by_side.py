#!/usr/bin/env python3
"""Builds the side-by-side page: one row per screen, our screenshot next to the competitor's, what is the Same, what Ours adds, what Theirs has,
and a verdict (better, on par or worse). Advisory since 2026-12-03 (owner: "let's, for now, remove any kind of checks & restriction"): a `worse` row, an
empty part or an unknown verdict is printed as a warning and the page is built anyway.

  side_by_side.py rows.json out.html

rows.json: {title, lede, rows: [{name, brief, ours: img, theirs: [img, ...], who, src, verdict, same: [..], ours_adds: [..], theirs_has: [..]}],
            others: [{img, who, src}]}   (images are paths relative to rows.json; they are embedded in the page)
"""
import base64
import html
import json
import sys
from pathlib import Path

VERDICTS = {'better': 'Better', 'on par': 'On par', 'worse': 'Worse'}
CSS = ':root{--ink:#14201a;--mute:#56655d;--line:#dfe5df;--acc:#0f7a62;--soft:#e1f1ea;--fixed:#5a74a6}\n*{box-sizing:border-box}body{margin:0;background:#eef1ed;color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif}\nmain{max-width:1500px;margin:0 auto;padding:24px}\nh1{font-size:22px;margin:0 0 4px}.lede{color:var(--mute);margin:0 0 16px}\n.score{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:20px}.score span{background:#fff;border:1px solid var(--line);border-radius:10px;padding:10px 14px;font-weight:600}\n.score b{font-size:20px;margin-right:6px}\n.pair{background:#fff;border:1px solid var(--line);border-radius:14px;padding:16px;margin-bottom:18px}\n.pair header{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:12px}.pair h2{font-size:17px;margin:0}\n.brief{font-size:12.5px;color:var(--mute);background:#f4f6f4;border-radius:6px;padding:3px 8px}\n.v{font-size:12px;font-weight:700;border-radius:999px;padding:3px 10px}.v.better{background:var(--acc);color:#fff}.v.par{background:#e7ecf5;color:var(--fixed)}\n.cols{display:grid;grid-template-columns:1fr 1fr;gap:14px;align-items:start}\nfigure{margin:0;display:flex;flex-direction:column;gap:6px}figcaption{font-size:12px;font-weight:700;color:var(--mute);text-transform:uppercase;letter-spacing:.04em}\nfigcaption a{color:inherit}figure img{width:100%;border:1px solid var(--line);border-radius:10px;display:block}\n.why{list-style:none;margin:12px 0 0;padding:0;display:grid;grid-template-columns:repeat(3,1fr);gap:10px}\n.why li{background:#f7f9f6;border-radius:8px;padding:8px 10px;font-size:13px}.why b{display:block;font-size:11.5px;color:var(--mute);text-transform:uppercase;letter-spacing:.04em;margin-bottom:2px}\n.why li:nth-child(2){background:var(--soft)}\n.others{display:grid;grid-template-columns:1fr 1fr;gap:14px}\n@media (max-width:900px){.cols,.why,.others{grid-template-columns:1fr}}'


def check(data):
    found = []
    for r in data['rows']:
        if r.get('verdict') not in VERDICTS:
            found.append(f'{r["name"]}: verdict {r.get("verdict")!r} is not better, on par or worse')
        for part in ('same', 'ours_adds', 'theirs_has'):
            if not r.get(part):
                found.append(f'{r["name"]}: {part} is empty (one line each: Same / Ours adds / Theirs has)')
    worse = [r['name'] for r in data['rows'] if r.get('verdict') == 'worse']
    if worse:
        found.append('worse than a competitor, so the owner may not approve yet: ' + ', '.join(worse))
    return found


def img(base, name, alt):
    raw = (base / name).read_bytes()
    mime = 'image/png' if name.endswith('.png') else 'image/jpeg'
    return f'<img src="data:{mime};base64,{base64.b64encode(raw).decode()}" alt="{html.escape(alt)}" loading="lazy">'


def build(data, base):
    def row(r):
        theirs = ''.join(img(base, t, r['who']) for t in r['theirs'])
        cls = {'better': 'better', 'on par': 'par', 'worse': 'worse'}.get(r.get('verdict'), 'par')
        why = ''.join(f'<li><b>{k}</b>{html.escape("; ".join(r.get(p) or []))}</li>' for k, p in (('Same', 'same'), ('Ours adds', 'ours_adds'), ('Theirs has', 'theirs_has')))
        return (f'<section class="pair"><header><h2>{html.escape(r["name"])}</h2><span class="v {cls}">{VERDICTS.get(r.get("verdict"), html.escape(str(r.get("verdict"))))}</span>'
                f'<span class="brief">{html.escape(r["brief"])}</span></header><div class="cols"><figure><figcaption>Ours</figcaption>{img(base, r["ours"], "Our " + r["name"])}</figure>'
                f'<figure><figcaption><a href="{r["src"]}">{html.escape(r["who"])}</a></figcaption>{theirs}</figure></div><ul class="why">{why}</ul></section>')
    count = {k: sum(r.get('verdict') == k for r in data['rows']) for k in VERDICTS}
    score = ''.join(f'<span><b>{count[k]}</b>{k}</span>' for k in VERDICTS)
    others = ''.join(f'<figure><figcaption><a href="{o["src"]}">{html.escape(o["who"])}</a></figcaption>{img(base, o["img"], o["who"])}</figure>' for o in data.get('others') or [])
    extra = f'<section class="pair"><header><h2>Same job, other vendors</h2></header><div class="others">{others}</div></section>' if others else ''
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(data["title"])}</title>'
            f'<style>{CSS}.v.worse{{background:#b3261e;color:#fff}}</style></head><body><main><h1>{html.escape(data["title"])}</h1><p class="lede">{html.escape(data["lede"])}</p>'
            f'<div class="score">{score}</div>{"".join(row(r) for r in data["rows"])}{extra}</main></body></html>')


def main(argv):
    path = Path(argv[1])
    data = json.loads(path.read_text())
    found = check(data)
    if found:
        print('side_by_side: warning (advisory), built anyway:\n' + '\n'.join(f'- {p}' for p in found))
    Path(argv[2]).write_text(build(data, path.parent))
    count = {k: sum(r.get('verdict') == k for r in data['rows']) for k in VERDICTS}
    print(f'side_by_side: {len(data["rows"])} rows, {count["better"]} better, {count["on par"]} on par, {count["worse"]} worse -> {argv[2]}')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
