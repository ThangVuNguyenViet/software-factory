#!/usr/bin/env bash
# Idempotent, user-space (no sudo) bootstrap for a Linux VM that runs local Claude Code threads (Remote Control).
# Run it on the VM. Installs pinned Node, Claude Code, the GitHub CLI and tmux check. Salvaged from god/worker/ops (archive/v1-custom-factory).
# Does NOT sign in to anything and never copies credentials: owner runs `claude auth login` (profile
# ~/.claude-<account>) and `gh auth login` once on the VM.
set -euo pipefail
umask 077
NODE_VER=24.22.3; GH_VER=${GH_VER:-}
B="$HOME/.local/bin"; O="$HOME/.local/opt"; mkdir -p "$B" "$O"
verify() { printf '%s  %s\n' "$1" "$2" | sha256sum -c - >/dev/null; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

# Node (pinned, checksummed from nodejs.org SHASUMS)
if [ ! -x "$O/node/node-v$NODE_VER-linux-x64/bin/node" ]; then
  mkdir -p "$O/node"; f="node-v$NODE_VER-linux-x64.tar.xz"
  curl -fsSL -o "$tmp/$f" "https://nodejs.org/dist/v$NODE_VER/$f"
  sum=$(curl -fsSL "https://nodejs.org/dist/v$NODE_VER/SHASUMS256.txt" | awk -v f="$f" '$2==f{print $1}')
  verify "$sum" "$tmp/$f"; tar -xJf "$tmp/$f" -C "$O/node"
fi
for b in node npm npx; do ln -sfn "$O/node/node-v$NODE_VER-linux-x64/bin/$b" "$B/$b"; done
export PATH="$B:$PATH"

# Claude Code
[ -x "$B/claude" ] || npm install -g --prefix "$HOME/.local" @anthropic-ai/claude-code

# GitHub CLI (latest unless GH_VER set; checksum from the release's own checksums file)
if [ ! -x "$B/gh" ]; then
  ver=${GH_VER:-$(curl -fsSL https://api.github.com/repos/cli/cli/releases/latest | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -1)}
  f="gh_${ver}_linux_amd64.tar.gz"; base="https://github.com/cli/cli/releases/download/v$ver"
  curl -fsSL -o "$tmp/$f" "$base/$f"
  sum=$(curl -fsSL "$base/gh_${ver}_checksums.txt" | awk -v f="$f" '$2==f{print $1}')
  verify "$sum" "$tmp/$f"; tar -xzf "$tmp/$f" -C "$tmp"; install -m 0755 "$tmp/gh_${ver}_linux_amd64/bin/gh" "$B/gh"
fi

command -v tmux >/dev/null || { echo "tmux is missing: install it (apt-get install tmux) so Remote Control survives a dropped connection" >&2; exit 1; }

echo "node $(node -v) | claude $(claude --version | head -1) | gh $(gh --version | head -1)"
echo "Owner steps (once): gh auth login; claude auth login"
echo "Then per repo: tmux new -s <repo>, and in it: claude remote-control --spawn worktree --name \"<vm>:<repo>\""
