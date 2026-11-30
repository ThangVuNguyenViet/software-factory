#!/bin/sh
# Installs the GOD gate pack. Copies (never links) so a worker who can edit a shared skill checkout cannot change the
# privileged code, and the privileged code never imports from a skill folder.
#
#   god/install.sh --bin <dir> --skill <dir> --state <dir> [--config <file>] [--dry-run]
#
#   --bin    privileged root: bin/{queue,review-gate,item-needs-you}.mjs, bin/spawn-gate.sh, lib/, templates/
#            (for GOD: ~/.orca/bots/god/gates). Made read-only (a-w) after copying.
#   --skill  the shared skill folder: SKILL.md, scripts/, templates/ (for GOD: ~/.orca/bots/god/skills/god-review-gates)
#   --state  the gate state directory; written to --config as {"stateDir": ...}. Refused inside a skill folder.
#   --config default ~/.config/god-gates/config.json
#
# It never moves or edits existing state; see god/docs/cutover.md for importing GOD's current state.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
BIN= SKILL= STATE= CONFIG="$HOME/.config/god-gates/config.json" DRY=0
while [ $# -gt 0 ]; do
  case "$1" in
    --bin) BIN=$2; shift 2;;
    --skill) SKILL=$2; shift 2;;
    --state) STATE=$2; shift 2;;
    --config) CONFIG=$2; shift 2;;
    --dry-run) DRY=1; shift;;
    *) echo "unknown argument $1" >&2; exit 2;;
  esac
done
[ -n "$BIN" ] && [ -n "$SKILL" ] && [ -n "$STATE" ] || { echo "usage: install.sh --bin <dir> --skill <dir> --state <dir> [--config <file>] [--dry-run]" >&2; exit 2; }
case "/$STATE/" in */skills/*|*/.agents/*|*/.claude/*|*/god-review-gates/*) echo "REFUSED: state $STATE is inside a skill folder" >&2; exit 1;; esac
case "/$BIN/" in */skills/*|*/.agents/*|*/.claude/*) echo "REFUSED: privileged bin $BIN is inside a skill folder" >&2; exit 1;; esac
run() { if [ "$DRY" = 1 ]; then echo "+ $*"; else "$@"; fi; }

run mkdir -p "$BIN/bin" "$SKILL" "$STATE" "$(dirname "$CONFIG")"
# privileged: real copies; the scripts import ../lib and ../templates from $BIN/bin
[ -d "$BIN/lib" ] && run chmod -R u+w "$BIN/bin" "$BIN/lib" "$BIN/templates" 2>/dev/null || true
run rm -rf "$BIN/lib" "$BIN/templates"
for f in queue.mjs review-gate.mjs item-needs-you.mjs spawn-gate.sh; do run cp "$HERE/privileged/bin/$f" "$BIN/bin/$f"; done
run cp -RL "$HERE/skill/god-review-gates/scripts/lib" "$BIN/lib"
run cp -RL "$HERE/skill/god-review-gates/templates" "$BIN/templates"
run chmod -R a-w "$BIN/bin" "$BIN/lib" "$BIN/templates"
# skill: a real folder (Orca skips linked skill folders)
run rm -rf "$SKILL/scripts" "$SKILL/templates"
run cp "$HERE/skill/god-review-gates/SKILL.md" "$SKILL/SKILL.md"
run cp -RL "$HERE/skill/god-review-gates/scripts" "$SKILL/scripts"
run cp -RL "$HERE/skill/god-review-gates/templates" "$SKILL/templates"
if [ "$DRY" = 1 ]; then echo "+ write $CONFIG {\"stateDir\": \"$STATE\"}"; else printf '{ "stateDir": "%s" }\n' "$STATE" > "$CONFIG"; fi
echo "Installed: privileged $BIN/bin (read-only), skill $SKILL, state $STATE, config $CONFIG"
