# Disabled GitHub Actions workflows

Kept for history only. GitHub runs only `.github/workflows/`, so nothing here runs.

Owner, 2026-11-13: our workflows run locally and never depend on GitHub Actions; issues and PRs are tracking only.
Each job moved to the Mac:

| Workflow | Runs now as |
| --- | --- |
| static.yml, static-checks.yml | `ship gate --static`, run by `bin/ship local-ci run` (posted as `local/static`) |
| ship-reviewed.yml, ship-reviewed-checks.yml | `ship/ready-gate.mjs` from `ship.json` `localCi.onPush`, run by the reactor through `bin/ship local-ci on-push` |
| ticket-loop.yml | `loop/scripts/reactor.py` (webhooks forwarded by `gh webhook forward`, sweep as fallback) runs `loop/scripts/on_github.py` |

`bin/ship local-ci no-actions`, a static step of `ship.json`, fails if a workflow file appears in `.github/workflows/` again.
