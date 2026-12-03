# Disabled GitHub Actions workflows

Kept for history only. GitHub runs only `.github/workflows/`, so nothing here runs.

Owner, 2026-11-13: our workflows run locally and never depend on GitHub Actions; issues and PRs are tracking only.
Each job moved to the Mac:

| Workflow | Runs now as |
| --- | --- |
| static.yml, static-checks.yml | `ship gate --static`, run by hand when someone chooses |
| ship-reviewed.yml, ship-reviewed-checks.yml | nothing: the ready gate and the review status were removed (owner, 2026-11-20) |
| ticket-loop.yml | `loop/scripts/reactor.py` (webhooks forwarded by `gh webhook forward`, sweep as fallback) runs `loop/scripts/on_github.py` |

Nothing checks that `.github/workflows/` stays empty any more.
