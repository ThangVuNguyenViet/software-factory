# AGENTS.md

Home repo for the owner's skills and templates. No orchestrator lives here: Orca (bots, `orca orchestration`, `orca.yaml`) runs the work. Read this file's rules, then the target repo's own AGENTS.md.

## Repos (read the repo's AGENTS.md first)
| Repo | Local path | GitHub |
| --- | --- | --- |
| baron | ~/Workspace/baron | ThangVuNguyenViet/baron |
| braise | ~/Workspace/braise | ThangVuNguyenViet/braise |
| carehub | ~/Workspace/carehub | Braise-Lab/carehub |
| paino | ~/Workspace/paino | Braise-Lab/paino |
| nestle-vn | ~/Workspace/nestle-vn | Braise-Lab/nestle-vn |
| kfc | ~/Workspace/kfc | Braise-Lab/kfc |
| recsys | ~/Workspace/recsys | Braise-Lab/recsys |

## Script boundary
- `skills/{name}/scripts/`: agent-only workflow helpers, documented in that skill's `SKILL.md`.
- `orca.yaml`, `justfile`, `scripts/`: repo and lifecycle commands (setup, verify, dev, archive, wt-status) for humans, CI and Orca's worktree bootstrap.
- `bin/`: shipped project executables only. Never a scratchpad for agent glue.

## Visual rule
To explain an architecture, workflow or plan, render a self-contained interactive HTML file with `interactive-explainer` and open it with `orca file open`. For PRs hand off with `visual-review` (verdict line, desktop and mobile screenshots for UI, one graph for structural changes).

## Working rules
- Reach other machines through Orca (`--environment my-pc`, `--environment brother-vm`) over Tailscale. Do not use SSH.
- No blocking Stop hooks. Safety checks are advisory.
- If the user explicitly asks to skip a step (a quick prototype, a spike), obey the user.
- Setup scripts fail loudly: no `|| true` that hides a broken step.
- Research and steal before inventing: for a new capability or UX pattern, read how 3-5 peers solve it first.
