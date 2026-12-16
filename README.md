# software-factory

Lean home repo: skills, templates and the Foreman's soul. No orchestrator; Orca runs the work.

The previous custom factory (dispatcher, god, loop, bin/, libexec/, docs/) is kept at the git tag `archive/v1-custom-factory`.

## Set up a fresh Mac or VM
1. Install Orca, sign in to Tailscale and pair the machine in Orca (`orca environment add`).
2. Install the Orca skills: `orca skills install --skill orchestration`, `--skill orca-cli`, `--skill orca-per-workspace-env`.
3. Install these skills: `npx skills add ThangVuNguyenViet/software-factory --global`.
4. In Orca create the **Foreman** bot (Claude Code, Sonnet, low/medium effort) and paste `orca/foreman-soul.md` as its SOUL.md.
5. In each repo copy from `templates/`: `orca.yaml`, `.worktreeinclude`, `orca-setup.sh` (as `scripts/orca-setup.sh`), `justfile`, and start the repo's AGENTS.md from `AGENTS.repo.md`.
6. On a new VM run `templates/vm-bootstrap.sh` in an Orca terminal on that machine.

## Layout
- `skills/`: interactive-explainer, review-artifact, research-and-product-design, ui-research, correct, bootstrap-project, pr-draft. Each skill's scripts live in its own `scripts/`; run `pnpm install` there before the first use.
- `templates/`: files copied into each repo.
- `standards/`: stack defaults.
- `orca/`: git backup of the Foreman SOUL.md.
