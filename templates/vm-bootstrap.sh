#!/usr/bin/env bash
# Idempotent, user-space (no sudo) bootstrap for an Orca worker VM. Run it in an Orca terminal on that machine
# (orca terminal create --environment <vm>), never over SSH. Tailscale must already be up on the VM.
# Installs pinned Node, Pi, Claude Code, GitHub CLI and the headless Orca runtime user service.
# Does NOT sign in to anything and never copies credentials: owner runs `claude auth login` (profile
# ~/.claude-<account>) and `gh auth login` once on the VM.
set -euo pipefail
umask 077
NODE_VER=24.22.3; ORCA_VER=1.4.279; GH_VER=${GH_VER:-}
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

# Pi and Claude Code
[ -x "$B/pi" ] || npm install -g --prefix "$HOME/.local" --ignore-scripts @earendil-works/pi-coding-agent
[ -x "$B/claude" ] || npm install -g --prefix "$HOME/.local" @anthropic-ai/claude-code

# GitHub CLI (latest unless GH_VER set; checksum from the release's own checksums file)
if [ ! -x "$B/gh" ]; then
  ver=${GH_VER:-$(curl -fsSL https://api.github.com/repos/cli/cli/releases/latest | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -1)}
  f="gh_${ver}_linux_amd64.tar.gz"; base="https://github.com/cli/cli/releases/download/v$ver"
  curl -fsSL -o "$tmp/$f" "$base/$f"
  sum=$(curl -fsSL "$base/gh_${ver}_checksums.txt" | awk -v f="$f" '$2==f{print $1}')
  verify "$sum" "$tmp/$f"; tar -xzf "$tmp/$f" -C "$tmp"; install -m 0755 "$tmp/gh_${ver}_linux_amd64/bin/gh" "$B/gh"
fi

# Headless Orca runtime as a user service. Binds to the Tailscale address when there is one (paired in Orca with
# 'orca environment add'), otherwise to loopback. Never public.
BIND="${ORCA_BIND:-$(tailscale ip -4 2>/dev/null | head -1)}"; BIND="${BIND:-127.0.0.1}"
R="$O/orca-server/$ORCA_VER/orca-server-$ORCA_VER-linux-x64"
if [ ! -x "$R/bin/orca-ide" ]; then
  mkdir -p "$O/orca-server"; f=orca-server-linux-x64.tar.gz
  curl -fsSL -o "$tmp/$f" "https://github.com/stablyai/orca/releases/download/v$ORCA_VER/$f"
  mkdir -p "$O/orca-server/$ORCA_VER"; tar -xzf "$tmp/$f" -C "$O/orca-server/$ORCA_VER"
fi
U="$HOME/.config/systemd/user"; mkdir -p "$U/orca-worker-runtime.service.d"
cat > "$U/orca-worker-runtime.service" <<UNIT
[Unit]
Description=Orca headless worker runtime
[Service]
ExecStart=$R/bin/orca-ide serve --port 6768 --bind $BIND --pairing-address $BIND:16768 --refuse-public
Restart=on-failure
RestartSec=3
[Install]
WantedBy=default.target
UNIT
printf '[Service]\nEnvironment=PATH=%%h/.local/bin:/usr/local/bin:/usr/bin:/bin\nEnvironment=PI_CLAUDE_CODE_CONFIG_DIR=%%h/.claude-hienvu\n' > "$U/orca-worker-runtime.service.d/10-env.conf"
mkdir -p "$HOME/.claude-hienvu"
# A unit created earlier with systemd-run is transient and cannot be enabled: stop it, then install the persistent one.
if systemctl --user show orca-worker-runtime.service -p FragmentPath --value 2>/dev/null | grep -q "^/run/"; then systemctl --user stop orca-worker-runtime.service || true; fi
systemctl --user daemon-reload; systemctl --user enable --now orca-worker-runtime.service >/dev/null

echo "node $(node -v) | pi $(pi --version) | claude $(claude --version | head -1) | gh $(gh --version | head -1) | orca $($R/bin/orca-ide --version)"
echo "service: $(systemctl --user is-active orca-worker-runtime.service)"
echo "Owner steps (once): gh auth login; CLAUDE_CONFIG_DIR=\$HOME/.claude-hienvu claude auth login"
