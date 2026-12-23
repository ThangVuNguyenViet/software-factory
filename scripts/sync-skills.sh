#!/usr/bin/env bash
# Copy each upstream skill in skills.lock into .claude/skills/<name>/ at its pinned commit, with its LICENSE.
# Run after changing a commit in skills.lock, then commit the result. A "-" commit is kept by hand (not synced).
# A path may list extra files after a comma (dir,file,file): they are copied into the skill keeping their repo-relative path.
# A path may end in ^folder+folder (dir^assets): those folders of the skill are left out (taste-skill without its 38 MB of assets).
# An agents/<name> entry is one agent file, copied to .claude/agents/<name>.md.
# Marketing skills go to launch-skills/<name>/, which no session loads by itself; app-playbook sends launch work there.
# ui-diff and projections get disable-model-invocation, so they cost no context until visual-review or the owner asks for them.
# pr, diagnosing-bugs and wizard (mattpocock) get it too: left alone they would step into every pull request and bug fix, which our own steps cover.
# pstack names its agents pstack:<name>, which only exists when it is installed as a plugin; the copy uses the plain name.
#   scripts/sync-skills.sh            # every entry
#   scripts/sync-skills.sh ui-diff    # one entry
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
plain_agent_names() {
  find "$1" -type f -name '*.md' ! -name 'NOTICE*' -exec sed -i.bak -E \
    -e 's/pstack:(poteto-agent|comment-sicko|thermo-nuclear)/\1/g' \
    -e 's/ Plugin agents register under the plugin namespace\. The bare name `poteto-agent` errors\.//' \
    -e 's#^(You are operating as poteto-mode.*)With no path, before any other work, search #\1With no path, use `.claude/skills/poteto-mode/SKILL.md` in the repository this file came from. If it is not there, before any other work, search #' {} +
  find "$(dirname "$1")" -name '*.md.bak' -delete
  if grep -rq 'bare name `poteto-agent` errors' "$1"; then echo "pstack changed its agent wording: update plain_agent_names" >&2; exit 1; fi
}
on_request_only() { sed -i.bak '1s/$/\ndisable-model-invocation: true/' "$1"; rm -f "$1.bak"; }
for want in "$@"; do
  grep -qE "^$want[[:space:]]" "$root/skills.lock" || { echo "no entry named $want in skills.lock" >&2; exit 1; }
done
grep -v '^#' "$root/skills.lock" | while read -r name repo commit path license; do
  [ -n "${name:-}" ] || continue
  [ $# -eq 0 ] || [[ " $* " == *" $name "* ]] || continue
  [ "$commit" != "-" ] || { echo "skip $name (kept by hand)"; continue; }
  src="$tmp/${repo//\//_}"
  [ -d "$src" ] || git clone -q --filter=blob:none "https://github.com/$repo" "$src"
  git -C "$src" -c advice.detachedHead=false checkout -q "$commit"
  if [[ "$name" == agents/* ]]; then
    mkdir -p "$root/.claude/agents"; cp "$src/$path" "$root/.claude/$name.md"; plain_agent_names "$root/.claude/$name.md"
    echo "synced $name ($license) from $repo@${commit:0:7}"; continue
  fi
  dest="$root/.claude/skills/$name"
  [ "$repo" != coreyhaines31/marketingskills ] || dest="$root/launch-skills/$name"
  rm -rf "$dest"; mkdir -p "$dest"
  IFS=, read -r dir extras <<<"$path"
  skip=""; case "$dir" in *^*) skip="${dir#*^}"; dir="${dir%%^*}";; esac
  cp -R "$src/$dir/." "$dest/"; rm -rf "$dest/.git"
  for left in ${skip//+/ }; do rm -rf "$dest/$left"; done
  for extra in ${extras//,/ }; do mkdir -p "$dest/$(dirname "$extra")"; cp "$src/$extra" "$dest/$extra"; done
  for f in LICENSE LICENSE.md LICENSE.txt NOTICE.md; do [ -f "$src/$f" ] && [ ! -f "$dest/$f" ] && cp "$src/$f" "$dest/$f"; done
  [ "$repo" != michael-denyer/pstack-claude ] || plain_agent_names "$dest"
  case "$name" in ui-diff|pr|diagnosing-bugs|wizard) on_request_only "$dest/SKILL.md";; esac
  printf '%s %s %s\n' "$repo" "$(git -C "$src" rev-parse HEAD)" "$path" > "$dest/UPSTREAM"
  echo "synced $name ($license) from $repo@${commit:0:7}"
done
