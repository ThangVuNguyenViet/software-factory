# Orca worktree setup script (software-factory#607)

`orca-setup.sh` is the script every repository carries as `scripts/orca-setup.sh`, with `orca.yaml` set to
`scripts: { setup: bash scripts/orca-setup.sh }`. It copies the main checkout's untracked `.env*` files, trusts the worktree in
`~/.pi/agent/trust.json`, installs from the tracked lockfiles (pnpm, yarn, npm, uv) offline-first and exits 0 with one line per failed
step. It works on the Mac, brother-vm (Linux) and my-pc (WSL). Repo-specific steps go in the two marked blocks (before and after the
installs); kfc's unpacks the pinned recsys module first. In use in kfc, recsys, braise-ai (belluni), config-app, fngr-food-be.
Moxie-Labs/config-app and fngr-food-be: commits are local until the thangmoxielabs GitHub email is verified.
