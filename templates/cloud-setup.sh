#!/usr/bin/env bash
# Claude Code cloud environment Setup script (Project settings > Cloud environment > Setup script).
# Runs as root on Ubuntu before each new session and is cached; keep it under 5 minutes. It cannot read the
# environment's variables or secrets. Fail loudly: no `|| true`. Repo dependencies install inside the session.
# Upstream skills themselves come from software-factory's .claude/skills (attach that repo to the project);
# this script installs only the tools those skills call, pinned and checksummed.
set -euo pipefail
BIN=/root/.local/bin; mkdir -p "$BIN"

# 1. Project toolchain (Node, pnpm, Flutter, Postgres, locales...). Add what the project's repos pin.

# 2. ui-diff's screenshot toolchain, pinned to the Playwright that the image already ships, so its browser
#    (PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers) matches and nothing is downloaded. The marker line must equal
#    the package list in .claude/skills/ui-diff/scripts/setup.sh, or ui-diff reinstalls with playwright@^1.
#    The image's Playwright sits in its own Node's globals, which a project's newer Node on PATH does not see.
PW_PKG=""
for root in "$(npm root -g)" /opt/node*/lib/node_modules /usr/local/lib/node_modules /usr/lib/node_modules; do
  if [ -f "$root/playwright/package.json" ]; then PW_PKG="$root/playwright/package.json"; break; fi
done
[ -n "$PW_PKG" ] || { echo "cloud-setup: no global Playwright in the image, so no browser version to match" >&2; exit 1; }
PW_VERSION=$(node -p "require('$PW_PKG').version")
UI_DIFF_HOME=/root/.cache/ui-diff; mkdir -p "$UI_DIFF_HOME"
( cd "$UI_DIFF_HOME"
  [ -f package.json ] || echo '{"name":"ui-diff-tools","private":true}' > package.json
  npm install --silent --no-audit --no-fund "playwright@$PW_VERSION" pixelmatch@5.3.0 pngjs@7.0.0 axe-core@4.10.3
  echo "playwright@^1 pixelmatch@5.3.0 pngjs@7 axe-core@4.10.3" > node_modules/.ui-diff-ok )

# 2b. visual-explainer's page check imports playwright-core from the skill's own folder (git-ignored node_modules).
if [ -d software-factory/.claude/skills/visual-explainer ]; then
  npm install --silent --no-save --no-audit --no-fund --prefix software-factory/.claude/skills/visual-explainer "playwright-core@$PW_VERSION"
fi

# 3. Projections CLI (githubnext/projections), release v0.7.0, checksum pinned here.
PROJ_SHA=fe8c198e579dfd583bbc53a38438128ffa6c1ba20ac784239e2383186b4525c6
if ! "$BIN/projections" --version 2>/dev/null | grep -q '^projections 0.7.0$'; then
  curl -fsSL -o /tmp/projections https://github.com/githubnext/projections/releases/download/v0.7.0/gh-projections-linux-amd64
  echo "$PROJ_SHA  /tmp/projections" | sha256sum -c - >/dev/null
  install -m 0755 /tmp/projections "$BIN/projections"; rm -f /tmp/projections
fi

# 4. taste-skill with its 38 MB of assets (for building pages): installed as a user skill, pinned. The pack holds the same commit without the
#    assets (design-taste-frontend: its rules, references and checkers, enough to review pictures), so review works without this step.
TASTE_COMMIT=952435f63acece7d2fcb4b4d3c1786c1c43603e0
if [ "$(cat /root/.claude/skills/taste-skill/.commit 2>/dev/null)" != "$TASTE_COMMIT" ]; then
  rm -rf /tmp/taste && git clone -q --filter=blob:none https://github.com/Leonxlnx/taste-skill /tmp/taste
  git -C /tmp/taste -c advice.detachedHead=false checkout -q "$TASTE_COMMIT"
  mkdir -p /root/.claude/skills && rm -rf /root/.claude/skills/taste-skill
  cp -R /tmp/taste/skills/taste-skill /root/.claude/skills/taste-skill && cp /tmp/taste/LICENSE /root/.claude/skills/taste-skill/
  echo "$TASTE_COMMIT" > /root/.claude/skills/taste-skill/.commit; rm -rf /tmp/taste
fi

# 5. The pack's skills and agents for sessions that have software-factory cloned but do not load its .claude folder (working folder is
#    another repo). Links, not copies: this script's result is cached, so a copy goes stale, and Claude Code lists a copied skill twice
#    (once more as software-factory:<name>) when it also loads the repo. A link to the same folder is listed once.
if [ -d software-factory/.claude/skills ]; then
  mkdir -p /root/.claude/skills /root/.claude/agents
  for dir in "$PWD"/software-factory/.claude/skills/*/; do
    name=$(basename "$dir")
    [ "$name" = "design-taste-frontend" ] && continue   # step 4's full copy has the same name
    rm -rf "/root/.claude/skills/$name"; ln -s "${dir%/}" "/root/.claude/skills/$name"
  done
  for agent in "$PWD"/software-factory/.claude/agents/*.md; do ln -sf "$agent" "/root/.claude/agents/$(basename "$agent")"; done
fi

echo "ui-diff tools: playwright $PW_VERSION | $("$BIN/projections" --version) | taste-skill ${TASTE_COMMIT:0:7}"
