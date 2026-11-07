# Software factory

The shared software factory used by every project: `bin/ship`, the ship procedure in `procedures/`, `bin/gh-agent`, `bin/worktree-sweep`, and the hub (`manage.py`, `projects.json`).

Start a dev server, container or headless browser from a Claude Code session with `bin/session-track` (`run -- <command>`, or `pid`, `container`). The hook `bin/session-clean` then stops what the session noted when it ends and runs `bin/worktree-sweep` on its repository; it touches no other process and no worktree with uncommitted changes. Install the hook once from the main checkout with `bin/session-clean --install`. Tests: `python3 -m unittest discover -s tests`.

Tickets are this repository's GitHub issues, because this serves every project ([docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)). Older tickets stay frozen as files in `docs/wayfinder/software-factory/issues`. The research behind them is in `docs/research`.

`deepseek-stack/bin/ship` stays the live copy until a later ticket points PATH here. `bin/ship` here is a copy of that script, and `manage.py` still needs `dsh-superagent-prototype` beside it, which is not in this repo.
