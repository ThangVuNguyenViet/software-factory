#!/usr/bin/env bash
# Copy each upstream skill in skills.lock into .claude/skills/<name>/ at its pinned commit, with its LICENSE.
# Run after changing a commit in skills.lock, then commit the result. A "-" commit is kept by hand (not synced).
#   scripts/sync-skills.sh            # every entry
#   scripts/sync-skills.sh ui-diff    # one entry
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
grep -v '^#' "$root/skills.lock" | while read -r name repo commit path license; do
  [ -n "${name:-}" ] || continue
  [ $# -eq 0 ] || [[ " $* " == *" $name "* ]] || continue
  [ "$commit" != "-" ] || { echo "skip $name (kept by hand)"; continue; }
  src="$tmp/${repo//\//_}"
  [ -d "$src" ] || git clone -q --filter=blob:none "https://github.com/$repo" "$src"
  git -C "$src" -c advice.detachedHead=false checkout -q "$commit"
  dest="$root/.claude/skills/$name"
  rm -rf "$dest"; mkdir -p "$dest"
  cp -R "$src/$path/." "$dest/"
  for f in LICENSE LICENSE.md LICENSE.txt NOTICE.md; do [ -f "$src/$f" ] && [ ! -f "$dest/$f" ] && cp "$src/$f" "$dest/$f"; done
  printf '%s %s %s\n' "$repo" "$(git -C "$src" rev-parse HEAD)" "$path" > "$dest/UPSTREAM"
  echo "synced $name ($license) from $repo@${commit:0:7}"
done
