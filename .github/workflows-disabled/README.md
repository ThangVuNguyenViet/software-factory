# Disabled GitHub Actions workflows

Kept for history only. GitHub runs only `.github/workflows/`, so nothing here runs.

Owner, 2026-11-13: our workflows run locally and never depend on GitHub Actions; issues and PRs are tracking only.
Each job moved to the Mac:

| Workflow | Runs now as |
| --- | --- |
| static.yml, static-checks.yml | `ship gate --static`, run by `bin/ship local-ci run` (posted as `local/static`) |
| ship-reviewed.yml, ship-reviewed-checks.yml | `libexec/fast-checks` from the pre-push hook, and the profile's gate step (sf#343) |
| ticket-loop.yml | `loop/scripts/on_github.py`, fired by the ship merge paths, the batch merge and a Pane's `pr.merged` event through `merge_event.py follow` (`runpane pr watch`, sf#343) |

`bin/ship local-ci no-actions`, a static step of `ship.json`, fails if a workflow file appears in `.github/workflows/` again.
