#!/usr/bin/env bash
# Starting point for a Claude Code cloud environment's Setup script (Project settings > Cloud environment > Setup script).
# Runs as root on Ubuntu before each new session and is cached; keep it under 5 minutes. It cannot read the environment's
# variables or secrets. Fail loudly: no `|| true`. Worked example: the CareHub draft in the project files (cloud-setup/setup.sh).
set -euo pipefail
BIN=/root/.local/bin; mkdir -p "$BIN"

# 1. The toolchain versions the repos pin (Node from nodejs.org, pnpm via corepack, Flutter, Java...). Delete what no repo uses.
# NODE_VERSION=24.x.y
# curl -fsSL "https://nodejs.org/dist/v$NODE_VERSION/node-v$NODE_VERSION-linux-x64.tar.xz" | tar -xJ -C /opt/node --strip-components=1
# COREPACK_ENABLE_DOWNLOAD_PROMPT=0 corepack enable --install-directory "$BIN" pnpm

# 2. System packages tests need (locales, Postgres, ffmpeg...).
# apt-get install -y --no-install-recommends <packages>

# Chromium and Playwright are pre-installed: never reinstall them. visual-review's screenshot script uses them.
# Repo dependencies install inside the session from lockfiles (the repo is not checked out yet when this runs).
