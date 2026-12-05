#!/usr/bin/env bash
# Runs in every new Orca worktree (orca.yaml scripts.setup). Same file on the Mac, brother-vm (Linux) and my-pc (WSL Ubuntu);
# only POSIX tools, with a fallback wherever a flag is macOS-only. Every step prints one line on failure and the script exits 0,
# so a failed step never blocks the worktree. SF_SKIP_SETUP_INSTALL=1 skips installs. Software-factory#607.
#   1. copy the main checkout's untracked env files (never committed)
#   2. trust the worktree path in ~/.pi/agent/trust.json (Pi's "Trust project folder?" prompt)
#   3. install dependencies from the lockfiles, offline-first
#   4. repo-specific steps (a block before the installs when others link to what it makes, and one after them)
root="$(pwd)"
say() { echo "setup: $*"; }

# Only linked worktrees; the main checkout is already set up.
[ -f .git ] || { say "main checkout; nothing to do"; exit 0; }
main="$(dirname "$(git rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")"

# 1. env files: .env and .env.* (not .env.example/.sample/.template) at depth 3 or less, only when the worktree lacks them.
if [ -d "$main" ] && [ "$main" != "$root" ]; then
  (cd "$main" && find . -maxdepth 3 \( -name node_modules -o -name .git -o -name worktrees \) -prune -o -type f \
      \( -name '.env' -o -name '.env.*' \) ! -name '*.example' ! -name '*.sample' ! -name '*.template' -print 2>/dev/null) |
  while read -r f; do
    git -C "$main" ls-files --error-unmatch "$f" >/dev/null 2>&1 && continue   # tracked: the checkout has it already
    [ -e "$root/$f" ] && continue
    mkdir -p "$root/$(dirname "$f")"
    cp -c "$main/$f" "$root/$f" 2>/dev/null || cp -p "$main/$f" "$root/$f" 2>/dev/null && say "copied $f from the main checkout" || say "could not copy $f"
  done
fi

# 2. Pi trust
trust="${PI_TRUST_FILE:-$HOME/.pi/agent/trust.json}"
if command -v python3 >/dev/null 2>&1; then
  python3 - "$trust" "$root" <<'PY' || say "could not write $trust; Pi may ask to trust this folder"
import json, os, sys
path, folder = sys.argv[1], os.path.realpath(sys.argv[2])
try:
    data = json.load(open(path))
except FileNotFoundError:
    data = {}
if not data.get(folder):
    data[folder] = True
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp%d" % os.getpid()
    json.dump(data, open(tmp, "w"), indent=2)
    os.replace(tmp, path)
PY
else
  say "python3 not found; Pi may ask to trust this folder"
fi

[ "${SF_SKIP_SETUP_INSTALL:-0}" = 1 ] && { say "SF_SKIP_SETUP_INSTALL=1; no installs"; exit 0; }

# 3a. repo-specific steps that must come before the installs
# none for this repository

# 3. dependencies, one install per tracked lockfile (pnpm, then yarn, then npm per folder; uv for uv.lock)
yarn_cmd() { if command -v yarn >/dev/null 2>&1; then yarn "$@"; else npx --yes yarn@1.22.22 "$@"; fi; }
install_dir() { # dir
  local dir="$1" kind="$2" rel
  rel="${dir#$root}"; rel="${rel#/}"; rel="${rel:-.}"
  say "$kind install in $rel"
  case "$kind" in
    pnpm) (cd "$dir" && pnpm install --frozen-lockfile --prefer-offline --silent) ;;
    yarn) (cd "$dir" && yarn_cmd install --frozen-lockfile --prefer-offline --silent) ;;
    npm) (cd "$dir" && npm ci --prefer-offline --no-audit --no-fund --silent) ;;
    uv)   (cd "$dir" && uv sync --frozen --offline 2>/dev/null || uv sync --frozen) ;;
    pub) (cd "$dir" && { flutter pub get --offline || flutter pub get; }) ;;
  esac >/dev/null 2>&1 || say "$kind install failed in $rel; run it there before building"
}
git ls-files | grep -E '(^|/)(pnpm-lock\.yaml|yarn\.lock|package-lock\.json|uv\.lock)$' | while read -r lock; do
  d="$(dirname "$lock")"; dir="$root/$d"; [ "$d" = . ] && dir="$root"
  case "$(basename "$lock")" in
    pnpm-lock.yaml) kind=pnpm ;;
    yarn.lock) kind=yarn ;;
    package-lock.json) [ -f "$dir/yarn.lock" ] && continue; kind=npm ;;   # a folder with yarn.lock installs with yarn
    uv.lock) kind=uv ;;
  esac
  case "$kind" in
    pnpm) command -v pnpm >/dev/null 2>&1 || { say "pnpm not found; skipping ${d}"; continue; } ;;
    uv) command -v uv >/dev/null 2>&1 || { say "uv not found; skipping ${d}"; continue; } ;;
  esac
  install_dir "$dir" "$kind"
done

# 4. repo-specific steps
# none for this repository

exit 0
