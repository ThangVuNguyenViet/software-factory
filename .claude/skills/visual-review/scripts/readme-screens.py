"""Print a Mermaid flowchart of a repo's screens from its screen-flow file, for the README's Screens graph.

    python3 readme-screens.py docs/ui/screen-flow.yaml [--changed id,id] [--group "App"]

Without --group: the overview, one box per area (public pages, sign-in, Get started, the app, Billing) with its screens
listed, and an arrow wherever a screen in one area opens a screen in another. With --group: that area's screens and
every link between them. --changed marks screens a PR changed, so a PR's README diff shows them.
"""

import re, sys, yaml

flow = yaml.safe_load(open(sys.argv[1], encoding="utf-8"))
changed = set(sys.argv[sys.argv.index("--changed") + 1].split(",")) if "--changed" in sys.argv else set()
screens = flow.get("screens") or {}
sidebar = flow.get("sidebar") or []

def group(sid, spec):
    route = (spec or {}).get("route")
    if sid.startswith("gs-"): return "Get started"
    if sid.startswith("billing"): return "Billing"
    if route is None: return "Sign in"
    if not route.startswith("/app"): return "Public pages"
    return "App"

node = lambda sid: re.sub(r"[^A-Za-z0-9_]", "_", sid)
label = lambda sid: sid.removeprefix("gs-").replace("-", " ").capitalize()
groups = {}
for sid, spec in screens.items():
    groups.setdefault(group(sid, spec), []).append(sid)

only = sys.argv[sys.argv.index("--group") + 1] if "--group" in sys.argv else None
area = {sid: group(sid, spec) for sid, spec in screens.items()}
out = ["flowchart TB"]
if only is None:
    for name in ["Public pages", "Sign in", "Get started", "App", "Billing"]:
        if name not in groups: continue
        names = ", ".join(("<b>" + label(sid) + "</b>") if sid in changed else label(sid) for sid in groups[name])
        mark = ":::changed" if changed & set(groups[name]) else ""
        out.append(f'  {node(name)}["<b>{name}</b><br/><small>{names}</small>"]{mark}')
    pairs = {}
    for sid, spec in screens.items():
        for link in (spec or {}).get("to") or []:
            a, b = area[sid], area.get(link["screen"])
            if b and a != b: pairs[(a, b)] = pairs.get((a, b), 0) + 1
    for sid in sidebar:
        if sid in area and area[sid] != "App":
            pairs.setdefault(("App", area[sid]), 0)
    for (a, b), n in sorted(pairs.items()):
        text = "sidebar" if n == 0 else f"{n} link" + ("s" if n > 1 else "")
        out.append(f'  {node(a)} -->|"{text}"| {node(b)}')
else:
    for sid in groups.get(only, []):
        mark = ":::changed" if sid in changed else (":::nav" if sid in sidebar else "")
        out.append(f'  {node(sid)}["{label(sid)}"]{mark}')
    for sid in groups.get(only, []):
        for link in (screens[sid] or {}).get("to") or []:
            if area.get(link["screen"]) == only:
                out.append(f"  {node(sid)} --> {node(link['screen'])}")
out.append("  classDef nav stroke-width:2px")
out.append("  classDef changed fill:#fff4d6,stroke:#9a6700,stroke-width:2px")
print("\n".join(out))
