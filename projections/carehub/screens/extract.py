"""CareHub's screens and the ways a person moves between them, from docs/ui/screen-flow.yaml.

One entity per screen (an address a person can open), one relationship per `to` link, labelled with what the
person presses. The picture of each screen is not a fact of the revision: attach_pictures.py adds it to a saved
extraction for a review.
"""

import yaml
from projections import request, result

FLOW = "docs/ui/screen-flow.yaml"
if not request.subject_exists(FLOW):
    result(entities={})
    raise SystemExit(0)

with open(f"{request.root}/{FLOW}", encoding="utf-8") as handle:
    flow = yaml.safe_load(handle)

sidebar = set(flow.get("sidebar") or [])
entries = {screen: entry for entry, screen in (flow.get("entries") or {}).items()}
entities, relationships = {}, {}
for screen, spec in (flow.get("screens") or {}).items():
    spec = spec or {}
    data = {}
    if spec.get("route"):
        data["route"] = spec["route"]
    if spec.get("click"):
        data["click"] = " then ".join(spec["click"])
    if spec.get("states"):
        data["states"] = [state["name"] for state in spec["states"]]
    if screen in sidebar:
        data["sidebar"] = True
    if screen in entries:
        data["entry"] = entries[screen]
    entities[f"screen:{screen}"] = {
        "kind": "screen",
        "label": ("Get started: " + screen[3:].replace("-", " ") if screen.startswith("gs-") else screen.replace("-", " ").capitalize()),
        "data": data,
        "evidence": [{"kind": "file", "source": FLOW}],
    }
    for link in spec.get("to") or []:
        key = f"to:{screen}->{link['screen']}"
        via = relationships.get(key, {}).get("data", {}).get("via", [])
        relationships[key] = {"kind": "opens", "from": f"screen:{screen}", "to": f"screen:{link['screen']}",
                              "data": {"via": sorted(set(via + [str(link.get("via", ""))]))}}

# The sidebar opens its screens from anywhere in the app: one entity for it, so a changed sidebar screen shows the
# sidebar among the screens it comes from.
if sidebar:
    entities["nav:sidebar"] = {"kind": "screen", "label": "Sidebar", "data": {"opens": "from every app screen"},
                               "evidence": [{"kind": "file", "source": FLOW}]}
    for screen in sorted(sidebar):
        relationships[f"sidebar->{screen}"] = {"kind": "opens", "from": "nav:sidebar", "to": f"screen:{screen}",
                                               "data": {"via": ["Sidebar"]}}

missing = {rel["to"] for rel in relationships.values()} - set(entities)
for target in sorted(missing):
    raise SystemExit(f"screen-flow.yaml links to {target}, which it does not list")
result(entities=entities, relationships=[{"id": key, **rel} for key, rel in relationships.items()])
