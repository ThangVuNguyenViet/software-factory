"""The screen atlas of a repo: a picture of every screen and every detail state its screen list names, at desktop and phone width.

    python3 atlas.py routes <ui-diff config> <screen-flow.yaml> <out config>    # what to photograph, as ui-diff capture routes
    python3 atlas.py tenants <ui-diff config> <checkout> <out folder>           # the test data's tenants, with the configured switches on
    python3 atlas.py index <checkout> <screen-flow.yaml> <ui-diff config> <shots> <atlas>  # copy the pictures in, write index.html

The screen list is the repo's docs/ui/screen-flow.yaml: a screen with a `route` gets a picture after its `click`s, and each of its
`states` gets its own picture after its own clicks, named `<screen>--<state>`. A click is `text:<words>` (the button, link, tab or
summary with those words) or a CSS selector. The config's `atlas` block adds `extra` routes the screen list leaves out (public pages),
the test-data tenants and the switches to turn on, so the pictures show what a seller sees.
"""

import html, json, shutil, sys
from pathlib import Path

import yaml
from PIL import Image, ImageChops

TEXT = ':is(button, a, [role=tab], summary):has-text("{}") >> visible=true >> nth=0'


def click(step):
    return {"click": TEXT.format(step[5:].replace('"', '\\"')) if step.startswith("text:") else step + " >> visible=true >> nth=0"}


def off(spec, switches):
    """The switches the screen or state is behind, when every one of them is off for the photographed tenant (else empty)."""
    named = spec.get("switch") or []
    named = [named] if isinstance(named, str) else named
    return [] if switches is None or not named or any(switches.get(name, {}).get("on") for name in named) else named


def shots(flow, switches=None, skipped=None):
    """Every picture the screen list asks for: (name, route, actions, label, via, screen). Screens and states behind a switch that is
    off go to `skipped` instead: no seller sees them."""
    out = []
    for screen, spec in (flow.get("screens") or {}).items():
        spec = spec or {}
        if not spec.get("route"):
            continue
        if off(spec, switches):
            skipped is not None and skipped.append((screen, off(spec, switches)))
            continue
        first = [click(step) for step in spec.get("click") or []]
        out.append((screen, spec["route"], first, screen, "", screen))
        for state in spec.get("states") or []:
            steps = [click(step) for step in state.get("click") or []]
            if not steps and not state.get("route"):
                continue  # a scroll-only state is already in the screen's full-page picture
            if off(state, switches):
                skipped is not None and skipped.append((f"{screen}--{state['name']}", off(state, switches)))
                continue
            out.append((f"{screen}--{state['name']}", state.get("route") or spec["route"], first + steps, state["name"], state.get("via", ""), screen))
    return out


def switches_of(config, checkout="."):
    source = (config.get("atlas") or {}).get("switchesFrom")
    return json.loads((Path(checkout) / source).read_text()) if source else None


def routes(config_file, flow_file, out_file):
    config = json.loads(Path(config_file).read_text())
    atlas = config.get("atlas") or {}
    wait = (config.get("routes") or [{}])[0].get("waitFor")
    flow = yaml.safe_load(Path(flow_file).read_text())
    listed = []
    for name, route, actions, *_, screen in shots(flow, switches_of(config)):
        entry = {"path": route, "name": name, "actions": [{"wait": 600}] + [a for act in actions for a in (act, {"wait": 900})]}
        if wait and (flow["screens"][screen] or {}).get("nav"):
            entry["waitFor"] = wait
        listed.append(entry)
    for extra in atlas.get("extra") or []:
        listed.append({"path": extra["path"], "name": extra["name"]})
    config["routes"] = listed
    if atlas.get("viewports"):
        config["viewports"] = atlas["viewports"]
    if atlas.get("css"):
        config["css"] = (config.get("css") or "") + atlas["css"]
    config.pop("atlas", None)
    Path(out_file).write_text(json.dumps(config, indent=2))
    print(f"atlas: {len(listed)} pictures per width", file=sys.stderr)


def tenants(config_file, checkout, out):
    atlas = json.loads(Path(config_file).read_text()).get("atlas") or {}
    shutil.copytree(Path(checkout) / atlas["tenants"], out, dirs_exist_ok=True)
    if atlas.get("switchesFrom"):
        shutil.copy(Path(checkout) / atlas["switchesFrom"], Path(out) / atlas["tenant"] / "switches.json")


def changed_from(state, first):
    """Where a state's picture starts to differ from its screen's first view (the opened detail), in pixels from the top."""
    if not first.exists():
        return 0
    one, two = Image.open(first).convert("L"), Image.open(state).convert("L")
    width, height = min(one.width, two.width), min(one.height, two.height)
    box = ImageChops.difference(one.crop((0, 0, width, height)), two.crop((0, 0, width, height))).point(lambda v: 255 if v > 24 else 0).getbbox()
    top = box[1] if box else height if two.height > height else 0
    return max(0, top - two.width // 12)


def webp(source, target, width, top=0):
    image = Image.open(source).convert("RGB")
    image = image.crop((0, top, image.width, min(image.height, top + image.width * 3)))
    image.thumbnail((width, width * 3))
    image.save(target, "WEBP", quality=80, method=4)
    return image.size


def index(checkout, flow_file, config_file, shots_dir, atlas_dir):
    flow = yaml.safe_load(Path(flow_file).read_text())
    config = json.loads(Path(config_file).read_text())
    shots_dir, atlas_dir = Path(shots_dir), Path(atlas_dir)
    manifest = {(m["name"], m["viewport"]): m for m in json.loads((shots_dir / "manifest.json").read_text())}
    views = list((config.get("atlas") or {}).get("viewports") or config.get("viewports") or {"desktop": 1, "mobile": 1})
    atlas_dir.mkdir(parents=True, exist_ok=True)
    (atlas_dir / "img").mkdir(exist_ok=True)
    def failed(entry):
        return entry.get("error") or (entry.get("status") or 0) >= 400

    taken = {path.name for path in shots_dir.glob("*.png") if not failed(manifest.get(tuple(path.stem.rsplit("__", 1)), {}))}
    named = {name for name, *_ in shots(flow, switches_of(config, checkout))} | {extra["name"] for extra in (config.get("atlas") or {}).get("extra") or []}
    retired = atlas_dir.parent / f"{atlas_dir.name}-retired"
    for old in atlas_dir.glob("*.png"):
        if old.name.rsplit("__", 1)[0] not in named:  # a screen or state the list no longer names; a failed capture keeps its last picture
            retired.mkdir(exist_ok=True)
            shutil.move(str(old), retired / old.name)
    for old in (atlas_dir / "img").glob("*.webp"):
        old.unlink()
    for name in taken:
        shutil.copy(shots_dir / name, atlas_dir / name)

    shown = []

    def figure(name, view, screen=None):
        png = f"{name}__{view}.png"
        entry = manifest.get((name, view)) or {}
        if not (atlas_dir / png).exists():
            why = entry.get("error") or (f"HTTP {entry['status']}" if entry.get("status") else "not captured")
            return f'<figure class="{view} missing"><figcaption>{view}: no picture ({html.escape(why[:140])})</figcaption></figure>'
        shown.append(png)
        top = changed_from(atlas_dir / png, atlas_dir / f"{screen}__{view}.png") if screen and screen != name else 0
        w, h = webp(atlas_dir / png, atlas_dir / "img" / f"{name}__{view}.webp", 1440 if view == "desktop" else 750, top)
        src = html.escape(f"img/{name}__{view}.webp")
        old = "" if png in taken else f" · kept from an earlier run ({html.escape(entry.get('error') or 'not captured')[:140]})"
        return (f'<figure class="{view}"><a href="{src}" target="_blank"><img loading="lazy" width="{w}" height="{h}" src="{src}" '
                f'alt="{html.escape(name)} at {view} width"></a><figcaption>{view}{" · from where it changes; the full-length page is " + html.escape(png) if top else ""}{old}</figcaption></figure>')

    rows, missing, skipped = [], [], []
    by_screen = {}
    for name, route, _, label, via, screen in shots(flow, switches_of(config, checkout), skipped):
        by_screen.setdefault(screen, []).append((name, route, label, via))
    sidebar = set(flow.get("sidebar") or [])
    for screen, spec in (flow.get("screens") or {}).items():
        spec = spec or {}
        if screen not in by_screen:
            if any(name == screen for name, _ in skipped):
                continue
            missing.append(f"<li><b>{html.escape(screen)}</b>: no address the test data can open (a sign-in form, a staff view or a step that needs a real payment or code)</li>")
            continue
        cards = []
        for name, route, label, via in by_screen[screen]:
            head = "First view" if name == screen else f"State: {html.escape(label)}"
            how = html.escape(" then ".join(spec.get("click") or []) if name == screen else via)
            cards.append(f'<div class="shot" id="{html.escape(name)}"><h3>{head}</h3><p class="how">{html.escape(route)}{" · " + how if how else ""}</p>'
                         f'<div class="pics">{"".join(figure(name, view, screen) for view in views)}</div></div>')
        tag = " · sidebar" if screen in sidebar else ""
        rows.append(f'<section id="s-{html.escape(screen)}"><h2>{html.escape(screen)}<small>{len(cards) - 1} states{tag}</small></h2>{"".join(cards)}</section>')
    for extra in (config.get("atlas") or {}).get("extra") or []:
        rows.append(f'<section id="s-{html.escape(extra["name"])}"><h2>{html.escape(extra["name"])}<small>public page</small></h2><div class="shot"><p class="how">{html.escape(extra["path"])}</p>'
                    f'<div class="pics">{"".join(figure(extra["name"], view) for view in views)}</div></div></section>')
    missing += [f"<li><b>{html.escape(name)}</b>: behind the {', '.join(names)} switch, off in {html.escape((config.get('atlas') or {}).get('switchesFrom', 'the switches used'))}</li>" for name, names in skipped]
    toc = "".join(f'<a href="#s-{html.escape(s)}">{html.escape(s)}</a>' for s in list(by_screen) + [e["name"] for e in (config.get("atlas") or {}).get("extra") or []])
    count = len(shown)
    page = TEMPLATE.replace("{{TOC}}", toc).replace("{{ROWS}}", "".join(rows)).replace("{{MISSING}}", "".join(missing) or "<li>None</li>") \
        .replace("{{COUNT}}", str(count)).replace("{{SCREENS}}", str(len(by_screen)))
    (atlas_dir / "index.html").write_text(page)
    print(f"atlas: {count} pictures, {len(by_screen)} screens -> {atlas_dir}/index.html", file=sys.stderr)


TEMPLATE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Screen atlas</title><meta name="claude:search" content="A screen atlas: a picture of every screen of an app and each detail state that shows after a press, at desktop and phone width, grouped by screen with a row of links to each. Click a picture to open it larger."><style>
body{font:15px/1.5 system-ui,sans-serif;margin:0;color:#1d1d1b;background:#f6f6f3}
header{padding:20px 24px 8px}h1{margin:0 0 4px;font-size:22px}
nav{position:sticky;top:0;background:#f6f6f3ee;padding:8px 24px;border-bottom:1px solid #dcdcd6;display:flex;gap:12px;font-size:13px;z-index:1;overflow-x:auto;white-space:nowrap}
section,.shot{scroll-margin-top:48px}
nav a{color:#3a5a8c;text-decoration:none}main{padding:8px 24px 40px}
section{margin:28px 0}h2{font-size:18px;margin:0 0 8px}h2 small{font-weight:400;color:#77776f;margin-left:10px;font-size:13px}
.shot{background:#fff;border:1px solid #dcdcd6;border-radius:8px;padding:12px;margin:10px 0}.shot h3{margin:0;font-size:14px}
.how{margin:2px 0 10px;color:#5b5b55;font-size:13px}.pics{display:flex;gap:16px;align-items:flex-start}
figure{margin:0}figure.desktop{flex:3;min-width:0}figure.mobile{flex:1;max-width:260px;min-width:0}
img{width:100%;height:auto;border:1px solid #e4e4de;border-radius:6px;display:block}
figcaption{font-size:12px;color:#77776f}.missing{padding:24px 8px;border:1px dashed #c9c9c0;border-radius:6px}
@media(max-width:700px){.pics{flex-direction:column}figure.mobile{max-width:none}}
</style></head><body><header><h1>Screen atlas</h1><p>{{COUNT}} pictures of {{SCREENS}} screens and their detail states, on labelled test data, at desktop (1440 px) and phone (375 px) width. Click a picture to open it; the full-size PNGs sit beside this page.</p></header>
<nav>{{TOC}}</nav><main>{{ROWS}}<section><h2>Screens with no picture</h2><ul>{{MISSING}}</ul></section></main></body></html>
"""

if __name__ == "__main__":
    command, *rest = sys.argv[1:]
    {"routes": routes, "tenants": tenants, "index": index}[command](*rest)
