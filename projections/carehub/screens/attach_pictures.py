"""Add each screen's picture to a saved "screens" extraction, for a review page.

    python3 attach_pictures.py <extraction.json> <out.json> <pictures folder>...

A picture is `<screen>__desktop.png` (and `__mobile.png`); a later folder wins, so pass the atlas at main first and
the run's own captures after it. The picture goes in `data.picture` as a small JPEG, so the comparison marks a screen
whose picture changed.
"""

import base64, io, json, sys
from pathlib import Path
from PIL import Image

source, target, *folders = sys.argv[1:]
document = json.loads(Path(source).read_text())
extraction = document.get("extraction", document)

def thumbnail(path, width):
    image = Image.open(path).convert("RGB")
    image = image.crop((0, 0, image.width, min(image.height, int(image.width * 1.25))))
    image.thumbnail((width, width * 2))
    out = io.BytesIO()
    image.save(out, "JPEG", quality=72)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue()).decode()

for entity in extraction["entities"]:
    screen = entity["id"].removeprefix("screen:")
    for view, width in (("desktop", 480), ("mobile", 160)):
        found = [Path(folder) / f"{screen}__{view}.png" for folder in folders]
        found = [path for path in found if path.exists()]
        if found:
            entity.setdefault("data", {})[f"picture-{view}"] = thumbnail(found[-1], width)

Path(target).write_text(json.dumps(document))
