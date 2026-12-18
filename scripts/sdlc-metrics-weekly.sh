#!/usr/bin/env bash
# Weekly spend report, run on the machine that holds the Claude Code transcripts.
# Usage: scripts/sdlc-metrics-weekly.sh OWNER/NAME [OUT_DIR]
# Schedule (cron, Mondays 07:00): 0 7 * * 1 /path/to/software-factory/scripts/sdlc-metrics-weekly.sh braise-lab/carehub ~/sdlc-report
set -euo pipefail
repo="${1:?repo OWNER/NAME}"
out="${2:-$HOME/sdlc-report}"
here="$(cd "$(dirname "$0")" && pwd)"
since="$(date -u -v-7d +%Y-%m-%dT%H:%M:%SZ 2>/dev/null || date -u -d '7 days ago' +%Y-%m-%dT%H:%M:%SZ)"
mkdir -p "$out"
python3 "$here/sdlc-metrics.py" --transcripts "$HOME/.claude/projects" --repo "$repo" --since "$since" \
  --html "$out/index.html" --json "$out/$(date -u +%F).json" | tee "$out/latest.md"
