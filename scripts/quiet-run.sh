#!/usr/bin/env bash
# Run a check command with output kept out of the transcript: on success print one line,
# on failure print the exit code and the last N lines (default 40). Full log goes to a file.
# Usage: scripts/quiet-run.sh [-n LINES] -- command args...
set -uo pipefail
n=40
if [ "${1:-}" = "-n" ]; then n="$2"; shift 2; fi
[ "${1:-}" = "--" ] && shift
[ "$#" -gt 0 ] || { echo "usage: quiet-run.sh [-n LINES] -- command..." >&2; exit 64; }
log="$(mktemp "${TMPDIR:-/tmp}/quiet-run.XXXXXX")"
"$@" >"$log" 2>&1
code=$?
if [ "$code" -eq 0 ]; then
  echo "ok: $* (log: $log)"
else
  tail -n "$n" "$log"
  echo "FAILED exit $code: $* (full log: $log)"
fi
exit "$code"
