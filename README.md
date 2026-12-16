# software-factory

The owner's skill pack (own skills plus pinned upstream ones), templates and stack defaults for Claude Code Projects. No orchestrator: the project's coordinator and threads run the work.

- Earlier custom factory (dispatcher, god, loop, bin/, libexec/, docs/): tag `archive/v1-custom-factory`.
- Orca-era home repo and the custom review scripts: commit `d734ece`.

## Use it in a Claude project
1. Attach this repo to the project, next to the product repos. Its `.claude/skills/` then load in every thread, cloud or local.
2. Paste `templates/claude-project-instructions.md` into Project settings > General > Project instructions, and add project-specific lines.
3. Give the project a cloud environment whose setup script starts from `templates/cloud-setup.sh`.
4. Attach the owner's private `home` repo to the project: humanizer and copywriting read the voice file at `me/voice/copy.md` there.

## Start a new repo
Copy `templates/AGENTS.repo.md` to `AGENTS.md` (with `CLAUDE.md` as a symlink to it), `templates/justfile` and `templates/.worktreeinclude`, then pick the file in `standards/` for its stack.

## Local machines
For local threads outside a project, install the same skills globally: `npx skills add ThangVuNguyenViet/software-factory --global`.
