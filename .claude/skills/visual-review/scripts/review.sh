#!/usr/bin/env bash
# One visual review of a PR, from the product repo's checkout (at fresh main): the screen atlas (ui-diff), every
# projection software-factory keeps for this repo (the screen graph with pictures, APIs...), one page that holds them,
# and the file list to publish. The agent then writes only the verdict and the summary into <out>/index.html.
#
#   bash review.sh --repo <name> --base <sha> --head <sha> --out <folder> [--routes "/a,/b"] [--no-ui] [--page-only]
#   bash review.sh --repo <name> --seed-atlas      # at main: the whole atlas, every screen and detail state, and its index.html
#
# --page-only rebuilds just the page from what <out> holds, e.g. after the agent adds flow.html (a visual-explainer replay).
#
# Needs: the cloud setup script's tools (ui-diff kit, projections CLI), python3 with PyYAML and Pillow.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"; SF="$(cd "$HERE/../../../.." && pwd)"
UIDIFF="$SF/.claude/skills/ui-diff/scripts"
REPO="" BASE="" HEAD="" OUT="" ROUTES="" UI=1 PAGE_ONLY=0 SEED=0
while [ $# -gt 0 ]; do case "$1" in
  --repo) REPO="$2"; shift 2;; --base) BASE="$2"; shift 2;; --head) HEAD="$2"; shift 2;;
  --out) OUT="$2"; shift 2;; --routes) ROUTES="$2"; shift 2;; --no-ui) UI=0; shift;; --page-only) PAGE_ONLY=1; shift;; --seed-atlas) SEED=1; shift;;
  *) echo "review.sh: unknown argument $1" >&2; exit 2;; esac; done
ATLAS="${ATLAS_DIR:-/mnt/project-files/atlas}/$REPO"
if [ "$SEED" = 1 ]; then
  # The public host (127.0.0.1) shows the landing page at /, as a visitor sees it; the app is at /app/ on it too.
  # The whole atlas: every screen in docs/ui/screen-flow.yaml with an address, each of its detail states (after its clicks), and the
  # config's extra pages, at desktop and phone width, on the repo's test data with the configured switches on. Writes <atlas>/index.html.
  [ -f docs/ui/screen-flow.yaml ] || { echo "review.sh: --seed-atlas reads docs/ui/screen-flow.yaml, which this repo lacks" >&2; exit 2; }
  CONFIG="$SF/ui-diff/$REPO.json"
  WORK="$(mktemp -d)"; SERVER=""
  trap 'rm -rf "$WORK"; [ -z "$SERVER" ] || kill -- -"$SERVER" 2>/dev/null; :' EXIT
  PORT="$(python3 -c 'import socket; s=socket.socket(); s.bind(("",0)); print(s.getsockname()[1])')"
  python3 "$HERE/atlas.py" routes "$CONFIG" docs/ui/screen-flow.yaml "$WORK/capture.json"
  python3 "$HERE/atlas.py" tenants "$CONFIG" . "$WORK/tenants"
  SERVE="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["atlas"]["devCommand"])' "$CONFIG")"
  SERVE="${SERVE//\{port\}/$PORT}"; SERVE="${SERVE//\{tenants\}/$WORK/tenants}"
  setsid bash -c "$SERVE" > "$WORK/serve.log" 2>&1 & SERVER=$!
  for _ in $(seq 120); do curl -sf -o /dev/null "http://127.0.0.1:$PORT/" && break; sleep 2; done
  curl -sf -o /dev/null "http://127.0.0.1:$PORT/" || { tail -20 "$WORK/serve.log" >&2; echo "review.sh: the app did not start" >&2; exit 1; }
  node "$UIDIFF/capture.cjs" --url "http://127.0.0.1:$PORT" --out "$WORK/shots" --config "$WORK/capture.json" --no-checks
  python3 "$HERE/atlas.py" index . docs/ui/screen-flow.yaml "$CONFIG" "$WORK/shots" "$ATLAS"
  echo "review.sh: atlas at $ATLAS (index.html)"; exit 0
fi
[ -n "$REPO" ] && [ -n "$BASE" ] && [ -n "$HEAD" ] && [ -n "$OUT" ] || { echo "review.sh: --repo, --base, --head and --out are required" >&2; exit 2; }
git cat-file -e "$BASE^{commit}" && git cat-file -e "$HEAD^{commit}" || { echo "review.sh: fetch both commits first" >&2; exit 2; }
mkdir -p "$OUT" "$ATLAS"; OUT="$(cd "$OUT" && pwd)"
SECTIONS=""
if [ "$PAGE_ONLY" = 1 ]; then
  [ -f "$OUT/ui/index.html" ] && SECTIONS+="ui "
  [ -f "$OUT/flow.html" ] && SECTIONS+="flow "
  for f in "$OUT"/*.inspector.html; do [ -e "$f" ] && SECTIONS+="$(basename "$f" .inspector.html) "; done
fi

if [ "$PAGE_ONLY" = 0 ]; then
# 1. Screen atlas: ui-diff on the affected screens, at desktop and phone width.
CONFIG="$SF/ui-diff/$REPO.json"
if [ "$UI" = 1 ] && [ -f "$CONFIG" ]; then
  ARGS=(--config "$CONFIG" --base "$BASE" --head "$HEAD" --keep --auto-routes)
  [ -n "$ROUTES" ] && ARGS+=(--routes "$ROUTES")
  bash "$UIDIFF/run.sh" "${ARGS[@]}"
  rm -rf "$OUT/ui" && cp -r .ui-diff/report "$OUT/ui"
  SECTIONS+="ui "
fi

# 2. Projections: copied in for the run (never committed), compared, removed.
DEFS="$SF/projections/$REPO"
if [ -d "$DEFS" ]; then
  [ ! -e .github/projections ] || { echo "review.sh: .github/projections already exists here; this repo keeps its own" >&2; exit 2; }
  mkdir -p .github/projections && cp -r "$DEFS"/. .github/projections/
  trap 'rm -rf .github/projections; rmdir .github 2>/dev/null || true' EXIT
  for def in .github/projections/*/projection.json; do
    id="$(basename "$(dirname "$def")")"
    # Skip a projection none of whose files changed: its relevance globs, else its inputs' paths. A projection with
    # pictures also runs when ui-diff took new ones, so a screen whose look changed is marked in the screen flow.
    { [ -f ".github/projections/$id/attach_pictures.py" ] && [ -d .ui-diff/shots/after ]; } || git diff --name-only "$BASE" "$HEAD" | python3 -c 'import fnmatch,json,sys; d=json.load(open(sys.argv[1])); i=d.get("inputs") or {}
pats=d.get("relevance") or [p for v in i.values() for p in (v if isinstance(v,list) else [v]) if isinstance(p,str)]
sys.exit(0 if not pats or any(fnmatch.fnmatch(f.strip(),p) or f.strip()==p for f in sys.stdin for p in pats) else 1)' "$def" || { echo "review.sh: $id: none of its files changed, skipped"; continue; }
    if [ -f ".github/projections/$id/attach_pictures.py" ]; then
      for side in base head; do
        rev="$BASE"; [ "$side" = head ] && rev="$HEAD"
        projections show "$rev" -p "$id" --trust --json > "$OUT/.$id-$side.json"
        python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); e=d["extraction"]; json.dump({"protocolVersion":0,"schema":e.get("schema","graph/v0"),"entities":e["entities"],"relationships":e.get("relationships",[])},open(sys.argv[1],"w"))' "$OUT/.$id-$side.json"
      done
      # The interactive flow (a click focuses any screen) is the projection's own page, when it has one.
      [ -f ".github/projections/$id/flow_page.py" ] && rm -rf "$OUT/$id-flow" && python3 ".github/projections/$id/flow_page.py" "$OUT/.$id-base.json" "$OUT/.$id-head.json" "$ATLAS" .ui-diff/shots/before .ui-diff/shots/after "$OUT/$id-flow"
      python3 ".github/projections/$id/attach_pictures.py" "$OUT/.$id-base.json" "$OUT/.$id-head.json" "$ATLAS" .ui-diff/shots/before .ui-diff/shots/after
      projections compare --before-extraction "$OUT/.$id-base.json" --after-extraction "$OUT/.$id-head.json" -p "$id" --trust --png "$OUT/$id.png" --html "$OUT/$id.inspector.html" > "$OUT/$id.txt"
      rm -f "$OUT/.$id-base.json" "$OUT/.$id-head.json"
    else
      projections compare "$BASE..$HEAD" -p "$id" --trust --png "$OUT/$id.png" --html "$OUT/$id.inspector.html" > "$OUT/$id.txt"
    fi
    grep -q "^No changes\|0 changes" "$OUT/$id.txt" && rm -f "$OUT/$id.png" "$OUT/$id.inspector.html" || SECTIONS+="$id "
  done
fi

# 3. Keep the atlas warm: each screen's newest picture at head.
[ -d .ui-diff/shots/after ] && cp .ui-diff/shots/after/*.png "$ATLAS/" 2>/dev/null || true

fi

# 4. The page: the template with a section per page made, in the order the owner reads them.
python3 - "$HERE/../templates/review-index.html" "$OUT" "$REPO" "$BASE" "$HEAD" $SECTIONS <<'PY'
import html, re, sys
from pathlib import Path
template, out, repo, base, head, *sections = sys.argv[1:]
titles = {"ui": ("Screens: before and after", "ui/index.html", 1400), "screens": ("Screen flow: the screens that lead to the change and where it leads", "screens.html", 900),
          "flow": ("Behaviour: the change replayed step by step", "flow.html", 1300)}
order = {"ui": 0, "screens": 1, "flow": 2}
parts = []
for n, key in enumerate(sorted(set(sections), key=lambda k: (order.get(k, 3), k)), 1):
    title, src, height = titles.get(key, (f"Structure: {key}", f"{key}.html", 700))
    note = (Path(out) / f"{key}.txt")
    lines = [l for l in (note.read_text().splitlines() if note.exists() else []) if re.match(r"^\d+ changes? |^  (Added|Removed|Modified|Renamed) ", l)][:6]
    words = html.escape(" ".join(l.strip() for l in lines))
    if (Path(out) / f"{key}-flow" / "index.html").exists():
        src = f"{key}-flow/index.html"
        body = f'<a href="{src}" target="_blank">Open full page</a> Click any screen to focus it.</p><iframe src="{src}" style="height:1100px" title="{html.escape(title)}"></iframe>'
    elif key in ("ui", "flow"):
        body = f'<a href="{src}" target="_blank">Open full page</a></p><iframe src="{src}" style="height:{height}px" title="{html.escape(title)}"></iframe>'
    else:
        body = f'</p><img src="{key}.png" alt="{html.escape(title)}" style="width:100%;border:1px solid #dcdcd6;border-radius:8px">'
    parts.append(f'<section><h2>{n}. {html.escape(title)}</h2><p class="why"><!-- WHY:{key} -->{words} {body}</section>')
page = Path(template).read_text().replace("{{REPO}}", html.escape(repo)).replace("{{BASE}}", base[:7]).replace("{{HEAD}}", head[:7]).replace("{{SECTIONS}}", "\n".join(parts))
Path(out, "index.html").write_text(page)
PY

# 5. What to publish with publish_files, served path = path under <out>.
# Projections' interactive pages (<id>.inspector.html) need a web worker, which an Artifact page blocks: keep them local.
( cd "$OUT" && find . -type f \( -name '*.html' -o -name '*.png' -o -name '*.apng' -o -name '*.webp' \) ! -name '*.inspector.html' ! -path './ui/issues/*' | sed 's#^\./##' | sort ) > "$OUT/publish.txt"
echo "review.sh: wrote $OUT/index.html ($(wc -l < "$OUT/publish.txt") files in publish.txt). Fill in VERDICT and SUMMARY, then publish."
