# Cutover of GOD to the gate pack, and rollback

GOD does this itself, later, after the pack's PR has passed an independent review. Nothing here was run against GOD's live home (`~/.orca/bots/god`) by the PR that adds it.

## What changes for GOD

| Before (live, item 34/47/56) | After (this pack) |
|---|---|
| `bin/queue.mjs`, `bin/review-gate.mjs`, `bin/item-needs-you.mjs`, `bin/spawn-gate.sh`, `bin/lib/policy.mjs` | `gates/bin/*` (privileged, read-only copy) plus `skills/god-review-gates/scripts/*` |
| `review-gate.mjs spec` | `skills/god-review-gates/scripts/spec.mjs` (round and `ui` from the counter and diff) |
| `review-gate.mjs assemble` / `check` | `scripts/assemble.mjs` / `scripts/check.mjs` |
| `state/` inside the bot home | `~/Library/Application Support/god-gates/state` (or `stateDir` in `~/.config/god-gates/config.json`) |
| `state/reviews.json` | `rounds.json` (per PR: implementor, rounds, Must-Fix and Should-Fix) |
| manifest v1, spec marker v1, approval v1 | v2 of each; v1 approvals are refused by assemble/check |
| briefs in `/tmp/god-specs` | briefs in `~/.orca/bots/god/specs/` (`/tmp` refused at enqueue) |
| `skills/workflow-gates`, `skills/orchestrator-report` | `skills/god-review-gates` (SKILL.md covers both; `report.mjs` moved, now with a blocked section) |

## Steps

1. **Freeze.** Drain nothing new: wait until `node bin/queue.mjs status` shows no reviewer in flight you still need, or note them.
2. **Back up** the live files: `tar czf ~/god-pre-item68-$(date +%Y%m%d%H%M).tgz -C ~/.orca/bots/god bin skills templates state SOUL.md`.
3. **Install** from a checkout of software-factory at the merged commit:
   `god/install.sh --bin ~/.orca/bots/god/gates --skill ~/.orca/bots/god/skills/god-review-gates --state "$HOME/Library/Application Support/god-gates/state"`
4. **Import the queue.** Copy whichever of these exist (live state has no `worker-queue.uncertain.json` today, so the copy must skip missing files):
   ```sh
   NEW="$HOME/Library/Application Support/god-gates/state"
   for f in worker-queue.json worker-queue.rejected.json worker-queue.uncertain.json spawn-log.json worker-telemetry.jsonl; do
     [ -f ~/.orca/bots/god/state/$f ] && cp ~/.orca/bots/god/state/$f "$NEW/$f" || echo "skip $f (not in live state)"
   done
   ```
   Count the queued jobs and their `/tmp` briefs at cutover time (`node -e` over `worker-queue.json`); the reviewer's dry run on 2026-11-30 found 21 queued, 17 with briefs under `/tmp/god-specs/...`. For each such job: move each brief that still exists to `~/.orca/bots/god/specs/` and rewrite its `specFile`. Run `node skills/god-review-gates/scripts/blocked.mjs`; any job it lists as `brief-missing` will be removed with an Item blocker on the first drain. Reviewer jobs in the old queue carry v1 specs and are refused at drain; rebuild them with `spec.mjs`.
5. **Seed the round counter.** For each open PR with a live reviewer or approval in `state/reviews.json`, record its implementor: `gates/bin/review-gate.mjs implementor --pr <o/r#n> --dispatch <implementorDispatch> --item <n>`. Rounds already done under v1 are not imported: the first v2 review of an open PR is round 1. If the owner wants the old rounds counted (e.g. #349 had three), say so and add them by hand with status `approve`/`must-fix`; that is a one-off owner decision, not a script.
6. **Point GOD at the new paths.** Replace `node bin/queue.mjs` with `node gates/bin/queue.mjs` (and the same for `review-gate.mjs`, `item-needs-you.mjs`) in `SOUL.md`, in GOD's automations, and in `report.mjs` callers (`GOD_QUEUE=~/.orca/bots/god/gates/bin/queue.mjs`). Remove `skills/workflow-gates` and `skills/orchestrator-report` from the bot home (keep them in the backup).
7. **Smoke check** (no launches): `node gates/bin/queue.mjs status`; `node gates/bin/review-gate.mjs rounds`; `node skills/god-review-gates/scripts/blocked.mjs`; `node skills/god-review-gates/scripts/report.mjs --text`.
8. **First real use:** the next PR a worker reports goes through steps 1-6 of `skills/god-review-gates/SKILL.md`.

## Rollback

1. `chmod -R u+w ~/.orca/bots/god/gates && rm -rf ~/.orca/bots/god/gates ~/.orca/bots/god/skills/god-review-gates`.
2. Restore from the backup: `tar xzf ~/god-pre-item68-<stamp>.tgz -C ~/.orca/bots/god` (bin, skills, templates, state and SOUL.md as they were).
3. Revert the path edits in `SOUL.md` and the automations (step 6), or restore SOUL.md from the backup.
4. Anything queued or approved under the pack after cutover is in the new state directory and is not visible to the old scripts. Re-queue those jobs with the old `bin/queue.mjs`; v2 approvals are not readable by the old `review-gate.mjs check`, so those PRs need an old-style review before a card.
5. Leave `~/.config/god-gates/config.json` and the new state directory in place for inspection; nothing in the old scripts reads them.
