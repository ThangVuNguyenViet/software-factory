"""Add each screen's picture to the two saved "screens" extractions of a review, Before and After.

    python3 attach_pictures.py <base.json> <head.json> <atlas> <before shots> <after shots>

A picture is `<screen>__desktop.png` (and `__mobile.png`). Every screen gets its atlas picture on both sides, so the
screens around a change have one. A screen ui-diff captured gets its before shot on the Before side and its after shot
on the After side only when the two differ beyond rendering noise, so the comparison marks exactly the screens whose
look changed. Pictures go in `data.picture-<view>` as small JPEGs.
"""

import base64, io, json, sys
from pathlib import Path
from PIL import Image, ImageChops

NOISE = 0.002  # share of pixels that may differ before a screen counts as changed

def thumbnail(path, width):
    image = Image.open(path).convert("RGB")
    image = image.crop((0, 0, image.width, min(image.height, int(image.width * 1.25))))
    image.thumbnail((width, width * 2))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()

def differs(a, b):
    one, two = Image.open(a).convert("RGB"), Image.open(b).convert("RGB")
    if one.size != two.size:
        return True
    box = ImageChops.difference(one, two).convert("L").point(lambda v: 255 if v > 24 else 0)
    return box.histogram()[255] / (one.width * one.height) > NOISE

def main():
    base_file, head_file, atlas, before_dir, after_dir = (Path(arg) for arg in sys.argv[1:])
    sides = {}
    for name, path in (("base", base_file), ("head", head_file)):
        document = json.loads(path.read_text())
        sides[name] = (path, document, document.get("extraction", document))

    for view, width in (("desktop", 480), ("mobile", 160)):
        screens = {entity["id"] for _, _, extraction in sides.values() for entity in extraction["entities"]}
        for entity_id in screens:
            screen = entity_id.removeprefix("screen:")
            name = f"{screen}__{view}.png"
            before, after, kept = before_dir / name, after_dir / name, atlas / name
            if before.exists() and after.exists() and differs(before, after):
                pictures = {"base": before, "head": after}
            else:
                same = after if after.exists() else before if before.exists() else kept if kept.exists() else None
                pictures = {"base": same, "head": same}
            for side, (_, _, extraction) in sides.items():
                for entity in extraction["entities"]:
                    if entity["id"] == entity_id and pictures[side]:
                        entity.setdefault("data", {})[f"picture-{view}"] = thumbnail(pictures[side], width)

    for path, document, _ in sides.values():
        path.write_text(json.dumps(document))


if __name__ == "__main__":
    main()
