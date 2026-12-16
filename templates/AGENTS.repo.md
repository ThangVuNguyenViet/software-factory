## Repo Scripts (Use These — Do Not Rewrite Ad-Hoc Scripts)
- `just verify` (or `./scripts/verify`) — lint, typecheck, and real integration checks
- `just dev` — start local app server
- `just wt-status` — print branch, dirty/unpushed status, and PR link

## Rules
- Put repeatable agent workflow helpers inside `skills/{name}/scripts/` and document them in `SKILL.md`; never drop ad-hoc scripts in `bin/`.
- When asked to visualize an architecture, workflow, or plan, render a self-contained interactive HTML file via `interactive-explainer` and open it with the active preview tool (`orca file open` or `html_render`).
- If the user explicitly asks to skip a step (e.g., quick prototype), obey the user.
