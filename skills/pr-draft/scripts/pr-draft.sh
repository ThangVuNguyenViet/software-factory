#!/usr/bin/env bash
# Push HEAD and open (or reuse) a Draft PR. Usage: pr-draft.sh [title]
set -euo pipefail
branch="$(git branch --show-current)"
[ -n "$branch" ] || { echo "pr-draft: detached HEAD; check out a branch first" >&2; exit 1; }
case "$branch" in main|master) echo "pr-draft: refusing to open a PR from $branch" >&2; exit 1;; esac
git push -u origin HEAD
if url="$(gh pr view --json url --jq .url 2>/dev/null)"; then
  echo "$url"; exit 0
fi
title="${1:-$(git log -1 --pretty=%s)}"
if [ -n "${PR_BODY_FILE:-}" ]; then
  gh pr create --draft --title "$title" --body-file "$PR_BODY_FILE"
else
  gh pr create --draft --title "$title" --body "Draft from \`$branch\` at $(git rev-parse --short HEAD)."
fi
