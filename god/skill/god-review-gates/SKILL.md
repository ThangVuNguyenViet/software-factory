---
name: god-review-gates
description: GOD's review loop and PR decision gates. Load before queuing a reviewer, building a reviewer spec, sending review findings to an implementor, building a review artifact, putting a PR Decision card on an Item, or answering what is blocked. The rules are in scripts; this skill says which script to run, what each refusal means, and which commands are privileged (installed separately, never edited from here).
---

# GOD review gates

The rules live in the scripts. Do not re-check them by hand and do not work around a refusal: fix the input, or tell the owner.

Two kinds of command:

- **Skill scripts** in `scripts/` (this folder): `spec.mjs`, `assemble.mjs`, `check.mjs`, `blocked.mjs`, `report.mjs`. They only read the gate state.
- **Privileged commands**, installed outside every skill folder (`$GOD_GATES_BIN`, for GOD `~/.orca/bots/god/bin`): `queue.mjs`, `review-gate.mjs`, `item-needs-you.mjs`, `spawn-gate.sh`. Only they write the gate state (rounds, approvals, findings, queue, blockers). Workers never run them and never edit their state. See `docs/trust-boundary.md` in the software-factory repo.

> **Advisory since 2026-12-03:** every "refused" below is now an `ADVISORY (not blocked)` line and the command carries on; see `god/README.md` for what still stops one. Follow the rules anyway: they are the intended flow.

The gate state directory is `GOD_STATE_DIR`, else `stateDir` in `~/.config/god-gates/config.json`, else `~/Library/Application Support/god-gates/state`. It must not be inside a skill folder; the privileged commands refuse one that is.

## The review loop (owner, 2026-11-30)

implement -> review round 1 -> fixes by the **same** implementor -> review round 2 -> only a verified Must-Fix loops past round 2 (the implementor fixes, a fresh reviewer re-verifies those Must-Fix ids only) -> otherwise the artifact lists the remaining Should-Fix items -> the owner answers Merge -> each remaining Should-Fix is filed as an issue with its priority (P0-P3).

- The round cap is never approval. A PR becomes merge-ready only with an approval of its live head from its last counted review round.
- Every reviewer is a fresh Pi `claude-code/claude-opus-5-5` worker at effort medium in a new Orca workspace (`orchestration worker-start --worktree new-child`), never a git worktree it makes itself. Every new worker is Pi.
- Fixes always go to the PR's recorded original implementor (`queue.mjs resume`). A new implementor is refused. On an Item whose PR has a recorded implementor, a resume to any other dispatch, or a new worker, is refused even when the brief carries no findings marker; `--not-fixes "<why>"` is only for work that is not fixes for that PR. Reviewers are never resumed.

## Steps

1. **Record the implementor** when it reports a PR (once): `review-gate.mjs implementor --pr <o/r#n> --dispatch <ctx> --item <n>`.
2. **Build the reviewer spec** in a durable folder (never `/tmp`):
   `node scripts/spec.mjs --pr <o/r#n> --head <sha> --implementor-dispatch <ctx> --ticket <url> [--spec-ref <ref>] --out ~/.orca/bots/god/specs/review-<n>-<sha7>.md`
   It picks the round (1, 2, or a Must-Fix re-verify) from the counter and derives `ui` from the diff's paths. `--ui` / `--no-ui` overrides the diff; the reviewer confirms either way.
   Refusals: a round still in flight, the head already approved or already Must-Fix, the cap reached with no open Must-Fix, another implementor.
3. **Queue it**: `queue.mjs enqueue --role reviewer --item <n> --repo <id> --pr <o/r#n> --head <sha> --implementor-dispatch <ctx> --spec-file <spec>`.
   The queue records round `<n>` and refuses anything step 2 would refuse, a spec for another round or head, and a moved head at drain.
4. **When the reviewer finishes**: `review-gate.mjs verify --manifest <its review-manifest.json>`.
   - exit 0: approval at `<state>/approvals/<key>.json`.
   - exit 3: Must-Fix. Send `<state>/findings/<key>.md` to the original implementor: `queue.mjs resume --dispatch <implementor> --item <n> --spec-file <that file>`. When the head changes, go to step 2 with a **new** reviewer.
   - exit 1: refused (stale head or base, wrong reviewer, missing evidence, missing visual verdict or uiCheck). The round stays in flight; `review-gate.mjs abandon --pr --round --reason --manifest <the refused manifest>` frees it, uncounted, then queue a fresh reviewer.
   - A reviewer that died or never finished: `abandon --pr --round --reason`. A reviewer Orca shows as finished cannot be abandoned while its manifest verifies (verify it; a Must-Fix counts); with no manifest at all, add `--no-manifest`.
5. **Artifact**: draft with `{{review:block}}`, `{{evidence:<scenario>.before|after}}`, `{{evidence:flow}}` (HTML also `{{evidence-text:<label>}}`), then
   `node scripts/assemble.mjs --approval <approval.json> --draft <draft> --out <artifact>`. The block shows the round, the visual verdict and the Should-Fix list with priorities.
6. **Card**: `item-needs-you.mjs --item <n> --ask "Merge <o/r#n>?" --option Merge --option "Send back" --option Hold --file <artifact> --approval <approval.json>`.
   `node scripts/check.mjs --approval <a> --artifact <f>` runs the same check without posting.
   `--no-pr` (plan or explainer cards) is refused when the Item links any PR in Orca or the round counter, or when its links cannot be read.
7. **After Merge**: file every Should-Fix on the approval as an issue with its priority.

## Design reviews (advice)

The same one reviewer also checks design. It writes `designCheck: { reviewer, why }` and, when `yes` (the diff changes services, APIs, data models, queues, workflows or dataflow), `design.diagrams` (before and after Archify diagrams) and design Must-Fix items. `verify` does not check these; the review page reuses the diagrams and verdict. See `templates/reviewer-spec.md` step 6.

## UI reviews

The reviewer writes `uiCheck: { derived, reviewer, why }`. When `reviewer` is `yes`, the manifest's `ui` block needs before/after per scenario, the Archify flow graph, goldens, the attestation, and `ui.visual`: three named widths (`{ name, width }`, each captured) and `hierarchy`, `spacing`, `clipping`, `consistency`, `accessibility`, each `{ result: pass|fail, note }`. A fail is a Must-Fix with `"visual": "<criterion>"`. A missing field is refused. Schema: `templates/review-manifest.schema.md`.

## What is blocked

`node scripts/blocked.mjs [--item <n>] [--json]` lists, per Item: a queued brief that is missing or under `/tmp`, jobs drain removed for a missing brief (also posted on the Item), refused jobs, uncertain launches, rounds in flight, PRs waiting on the implementor's fix, and PRs at the cap with no approval. `scripts/report.mjs` is GOD's full status digest and includes the same section.

## Briefs

Every brief (`--spec-file`) must be a durable file. `/tmp`, `/private/tmp`, `/var/folders` and the system temp dir are refused at enqueue, as are missing or empty files. A brief that disappears after enqueue fails once at drain: the job is removed and a named blocker goes on its Item.
