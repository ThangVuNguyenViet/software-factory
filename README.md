# Software factory

The shared software factory used by every project: `bin/ship`, the ship procedure in `procedures/`, `bin/gh-agent`, `bin/worktree-sweep`, and the hub (`manage.py`, `projects.json`).

Run a skill's procedure with `bin/skill-run <skill-dir> --input start.json`, not `aip run`: it skips a run that overlaps, logs one line per step to `runs/<skill>.jsonl`, stops what the steps left running, and prints only what the agent must judge. `bin/skill-run report` prints the counts and durations.

Start a dev server, container or headless browser from a Claude Code session with `bin/session-track` (`run -- <command>`, or `pid`, `container`). The hook `bin/session-clean` then stops what the session noted when it ends and runs `bin/worktree-sweep` on its repository; it touches no other process and no worktree with uncommitted changes. Install the hook once from the main checkout with `bin/session-clean --install`. Tests: `python3 -m unittest discover -s tests`.

An explainer page (the domain-explainer skill) is written as JSON and drawn by script: `skills/domain-explainer` is its procedure, `explainer/explainer.schema.json` the shape of the JSON, `bin/check-explainer` the checks before posting, and `explainer/render-explainer.mjs` the page with its swimlane graph and clickable screens. `explainer/examples/sc-4.json` is the SC-4 page as data. Tests: `node --test explainer/*.test.mjs`.

Add a linter to a codebase that already has many findings with `bin/ratchet --name <eslint|ruff|dart|clippy> --baseline <file.json> -- <linter command>`: it fails only when a file gains findings of a rule, `--update` shrinks the baseline, and a suppression in code needs a date and a reason (`ratchet-ignore <rule> until 2026-12-31: <reason>`). Its header lists the machine-output flag each linter needs.

When the owner corrects an agent, the `correct` skill (`.claude/skills/correct`, adapted from pstack under MIT, see `NOTICE`) turns the mistake into a check at the highest layer that works and proves it fails on the real past mistake. Each AGENTS.md pairs its rules with what enforces them in a `Rule | Enforced by` table; `bin/rule-table --check AGENTS.md` lists the rules enforced by `none` and fails when an enforcer path no longer exists.

Tickets are this repository's GitHub issues, because this serves every project ([docs/agents/issue-tracker.md](docs/agents/issue-tracker.md)). Older tickets stay frozen as files in `docs/wayfinder/software-factory/issues`. The research behind them is in `docs/research`.

A project's `ship.json` lists its checks as named steps, `{"steps": [{"name": "lint", "run": "<command>", "static": true}, {"name": "tests", "run": "<command>"}]}`, or one `{"gate": "<command>"}`. `ship gate` runs the static steps first, stops at the first failure, and writes each step's name, exit code and seconds to `gate.json`; `ship gate --static` runs only the static ones, for CI.

CI runs that same `ship gate --static` on every PR through the reusable workflow `.github/workflows/static.yml`. A project adds a caller of six lines (this repository's `.github/workflows/static-checks.yml` is one) and names its toolchains and install command in ship.json: `"ci": {"toolchains": {"node": "26", "python": "3.12", "uv": "latest", "pnpm": "10", "flutter": "3.47.6", "rust": "toolchain-file"}, "install": "<command>"}`. Each repository needs the secret `SOFTWARE_FACTORY_READ_TOKEN` (read-only Contents on this repository). The Braise-Lab repositories call the copy in `Braise-Lab/nestle-vn`, because GitHub does not let them call a private workflow of another owner. The run summary records the billed minutes.

The AI review converges: `ship review start --report DIR` opens a round (refused after three, so the approach is rethought and the owner decides) and writes the diff to read, only what changed since the last round after the first; `ship review record --report DIR --findings FILE` keeps only new bug and security classes as blocking, passes decisions to the owner, drops style and any class already posted, and logs rounds-to-pass to `runs/review-rounds.jsonl`.

`deepseek-stack/bin/ship` stays the live copy until a later ticket points PATH here. `bin/ship` here is a copy of that script, and `manage.py` still needs `dsh-superagent-prototype` beside it, which is not in this repo.
