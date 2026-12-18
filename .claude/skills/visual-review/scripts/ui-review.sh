#!/usr/bin/env bash
# The three UI skills (impeccable, taste, design-os) over one screenshot folder, in one command. Each skill reads the pictures
# (as taken by shots.mjs) and writes <folder>/review-<skill>.md; summary.md lists which ran and their findings count. A skill that
# can't load here is named in summary.md as "did not run", never skipped silently.
#
#   bash ui-review.sh <screenshot folder> [--checkout <product checkout>] [--skills impeccable,taste,design-os] [--model <model>] [--dry-run]
#
# The skills load from this pack's .claude/skills (software-factory attached to the project): impeccable, design-taste-frontend (taste-skill
# at the pinned commit without its assets) and design-os. Needs the `claude` CLI signed in. The product checkout (default: current directory) gives the skills its PRODUCT.md and DESIGN.md.
set -euo pipefail
FOLDER="${1:-}"; [ -n "$FOLDER" ] && [ -d "$FOLDER" ] || { echo "usage: ui-review.sh <screenshot folder> [--checkout dir] [--skills a,b,c] [--model m] [--dry-run]" >&2; exit 2; }
shift
CHECKOUT="$PWD" SKILLS="impeccable,design-taste-frontend,design-os" MODEL="" DRY=0
while [ $# -gt 0 ]; do case "$1" in
  --checkout) CHECKOUT="$2"; shift 2;; --skills) SKILLS="$2"; shift 2;; --model) MODEL="$2"; shift 2;; --dry-run) DRY=1; shift;;
  *) echo "ui-review.sh: unknown argument $1" >&2; exit 2;; esac; done
FOLDER="$(cd "$FOLDER" && pwd)"
ls "$FOLDER"/*.png >/dev/null 2>&1 || { echo "ui-review.sh: no .png files in $FOLDER" >&2; exit 2; }
: > "$FOLDER/summary.md"
echo "# UI review of $(basename "$FOLDER")" >> "$FOLDER/summary.md"
IFS=',' read -r -a LIST <<< "$SKILLS"
review() {
  local skill="$1" report="$FOLDER/review-$1.md"
  how=""
  [ "$skill" = "design-os" ] && how=" design-os is a CLI router and cannot run on pictures: read its docs/cookbook.md, take the Audit and Verify recipe's gates (typography, spacing, WCAG 2.2 AA contrast, the 2:1 art direction where it applies) and judge each picture against them by eye, naming the gate each finding breaks."
  prompt="Use the $skill skill to review the screenshots in $FOLDER (every .png: <screen>-<en|vi>-<width>.png, desktop 1440 and phone 375, English and Vietnamese). Read each picture, judge it against the product's PRODUCT.md and DESIGN.md, and write only findings to $report as a numbered list: severity (P1 blocks, P2 should fix, P3 optional), the screen and width, what is wrong, how to fix it.$how State at the top which pictures you read. Do not edit any code. If the $skill skill cannot load, write 'DID NOT RUN' and why, and nothing else."
  if [ "$DRY" = 1 ]; then echo "[$skill] $prompt"; return; fi
  ( cd "$CHECKOUT" && claude -p ${MODEL:+--model "$MODEL"} --allowedTools "Read,Skill,Write,Bash" -- "$prompt" >/dev/null ) || echo "ui-review.sh: $skill run failed" >&2
}
# The skills read the same pictures and write their own files, so they run side by side; the summary is written in order afterwards.
for skill in "${LIST[@]}"; do review "$skill" & done
wait
for skill in "${LIST[@]}"; do
  report="$FOLDER/review-$skill.md"
  [ "$DRY" = 1 ] && continue
  if [ ! -s "$report" ]; then echo "- $skill: did not run (no report written)" >> "$FOLDER/summary.md"
  elif head -3 "$report" | grep -q "DID NOT RUN"; then echo "- $skill: did not run ($(head -3 "$report" | tr '\n' ' '))" >> "$FOLDER/summary.md"
  else echo "- $skill: ran, $(grep -cE '^[0-9]+\.' "$report") findings, see review-$skill.md" >> "$FOLDER/summary.md"; fi
done
[ "$DRY" = 1 ] || cat "$FOLDER/summary.md"
