"""The interactive screen flow of a review: one page where a person focuses a screen and steps to any neighbour.

    python3 flow_page.py <base.json> <head.json> <atlas> <before shots> <after shots> <out folder>

Reads the two saved "screens" extractions (Before and After) and the screen pictures, and writes <out>/index.html
with the pictures beside it in <out>/img/ as full-width WebP. The page opens on the first changed screen: the
screens that lead to it on the left, the screens it leads to on the right, each arrow named by what a person presses.
A click on any screen focuses it. A screen counts as changed when its links changed or its pictures differ beyond
noise (attach_pictures.differs), so the page and the projection's comparison agree.
"""

import json, sys
from pathlib import Path
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from attach_pictures import differs  # noqa: E402

base_file, head_file, atlas, before_dir, after_dir, out = (Path(arg) for arg in sys.argv[1:])
(out / "img").mkdir(parents=True, exist_ok=True)

def load(path):
    document = json.loads(path.read_text())
    extraction = document.get("extraction", document)
    return {e["id"]: e for e in extraction["entities"]}, {r["id"]: r for r in extraction.get("relationships", [])}

base_nodes, base_links = load(base_file)
head_nodes, head_links = load(head_file)

def picture(screen, view, side_dir, name):
    for path in ([side_dir / f"{screen}__{view}.png"] if side_dir else []) + [atlas / f"{screen}__{view}.png"]:
        if path.exists():
            target = out / "img" / f"{name}.webp"
            image = Image.open(path).convert("RGB")
            image.thumbnail((2000, 4000))  # sharp on a retina screen at the page's widest, and a few hundred KB
            image.save(target, "WEBP", quality=86, method=4)
            return f"img/{name}.webp"
    return None

nodes, edges = [], []
for entity_id in sorted(set(base_nodes) | set(head_nodes)):
    entity = head_nodes.get(entity_id) or base_nodes[entity_id]
    screen = entity_id.split(":", 1)[1]
    status = "added" if entity_id not in base_nodes else "removed" if entity_id not in head_nodes else "same"
    pics = {}
    for view in ("desktop", "mobile"):
        b, a = before_dir / f"{screen}__{view}.png", after_dir / f"{screen}__{view}.png"
        if b.exists() and a.exists() and differs(b, a):
            pics[view] = {"before": picture(screen, view, before_dir, f"{screen}.{view}.before"),
                          "after": picture(screen, view, after_dir, f"{screen}.{view}.after")}
            if status == "same":
                status = "modified"
        else:
            one = picture(screen, view, after_dir if a.exists() else before_dir if b.exists() else None, f"{screen}.{view}")
            if one:
                pics[view] = {"after": one}
    nodes.append({"id": entity_id, "label": entity.get("label", screen), "route": (entity.get("data") or {}).get("route", ""),
                  "status": status, "pics": pics})

for link_id in sorted(set(base_links) | set(head_links)):
    link = head_links.get(link_id) or base_links[link_id]
    before, after = base_links.get(link_id), head_links.get(link_id)
    status = "added" if not before else "removed" if not after else "modified" if before != after else "same"
    edges.append({"from": link["from"], "to": link["to"], "via": ", ".join(v for v in (link.get("data") or {}).get("via", []) if v),
                  "status": status})

for node in nodes:
    if node["status"] == "same" and any(e["status"] != "same" and node["id"] in (e["from"], e["to"]) for e in edges if e["from"] == node["id"]):
        node["status"] = "modified"

page = (Path(__file__).parent / "flow_page.html").read_text()
(out / "index.html").write_text(page.replace("/*DATA*/null", json.dumps({"nodes": nodes, "edges": edges})))
print(f"flow_page: {len(nodes)} screens, {sum(n['status'] != 'same' for n in nodes)} changed -> {out}/index.html")
