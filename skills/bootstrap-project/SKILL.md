---
name: bootstrap-project
description: Scaffold a new repo from this repo's templates and register it in the repo index. Use when the user starts a new project, or says "bootstrap", "new repo", or "set this repo up like the others".
---

# bootstrap-project

1. Create the repo (`gh repo create`) and clone it under ~/Workspace.
2. Copy from `templates/` in software-factory:
   - `orca.yaml`
   - `.worktreeinclude`
   - `orca-setup.sh` to `scripts/orca-setup.sh` (executable)
   - `justfile`
   - `AGENTS.repo.md` to `AGENTS.md`, plus a `CLAUDE.md` symlink to it
3. Fill in the `just verify`, `just dev` and stack-specific commands. Pick the right file in `standards/`.
4. Add a repo-specific block to `scripts/orca-setup.sh` only where the repo needs one (it already installs from tracked lockfiles).
5. Add the repo to the table in software-factory's AGENTS.md and commit.
6. Test: create a worktree with Orca and confirm setup runs without errors.
