Independent review of PR {{PR}} at frozen head `{{HEAD}}`: round {{ROUND}} ({{KIND}}).

You are a fresh reviewer. You did not write this change and you share nothing with the worker that did.
Your inputs are only these:

- PR: https://github.com/{{REPO}}/pull/{{N}}
- Diff: `gh pr diff {{N}} -R {{REPO}}` (check `gh pr view {{N}} -R {{REPO}} --json headRefOid,baseRefOid` still gives head `{{HEAD}}`)
- Ticket: {{TICKET}}
- Spec: {{SPEC_REF}}
- UI change (derived from the diff): {{UI}}. {{UI_WHY}}

Do not read the implementor's chat, notes, scratch files or worktree, and do not take its claims on trust.
The PR body and any review artifact in the PR are claims to check, not evidence.
<!-- reverify:start -->

## This is a Must-Fix re-verify, not a full review

The two full review rounds are spent. Check only that each Must-Fix below is fixed at `{{HEAD}}` and that the fix broke
nothing next to it. For each id write `reverify: [{ "id", "result": "fixed" | "not-fixed", "seen" }]` in the manifest.
A Must-Fix that is not fixed goes back into `mustFix` with the same `id`. A new defect the fix introduced is a new Must-Fix.
Should-Fix notes from earlier rounds are not re-reviewed.

{{MUST_FIX_LIST}}
<!-- reverify:end -->

## What to do

1. Check out `{{HEAD}}` in the Orca workspace you were started in (`git fetch origin {{HEAD}} && git checkout --detach {{HEAD}}`).
   If the PR head is no longer `{{HEAD}}`, stop and report `stale-head`. Do not review a different head.
   Never create a git worktree (`git worktree add`, `claude --worktree`, a `.worktrees/` folder): Orca creates and cleans every worktree,
   and one it did not create is never cleaned. For the base commit (the before screenshots or the base branch's own test run), use this
   same workspace: finish the work at `{{HEAD}}`, then `git checkout --detach <base sha>`, do the base run, and `git checkout --detach {{HEAD}}`
   again. Keep scratch files untracked so the switch carries them. When you need both trees at once, export the base as a plain folder
   instead: `mkdir -p ~/tmp/review-base-<pr> && git archive <base sha> | tar -x -C ~/tmp/review-base-<pr>`, and delete that folder before you report.
2. Read the ticket and spec, then the diff. List every claim the PR makes (behaviour, tests, numbers).
3. Verify each claim yourself: run the tests, type checks and lint the repo uses, and any scenario the ticket names.
   Record the exact commands and outcomes. Name failures that also happen on the base branch.
4. Do not edit product code, push, comment on the PR, or open PRs. Scratch tests you write to check a claim stay in your worktree.
5. Confirm the UI classification: write `uiCheck: { "derived": "{{UI}}", "reviewer": "yes" | "no", "why": "..." }`.
   Say `yes` when anything a person sees changes (layout, copy, colour, state, a rendered chart), whatever the paths say.
   When you say `yes`, the `ui` block below is required even if the derived answer was `no`.
6. Design check (advice, one reviewer for everything): write `designCheck: { "reviewer": "yes" | "no", "why": "..." }`. Say `yes` when
   the diff changes services, APIs, data models, queues, workflows or dataflow (who owns what data, what calls what, what runs when), whatever
   the paths say; `no` for a change that touches none of them. When `yes`, the `design` block below is part of your review.
<!-- design:start -->
   - Check the change against the spec and the repo's architecture docs (`docs/`, `AGENTS.md`, ADRs, `GLOSSARY.md`, a saved screen or service map).
   - Draw the **before** (base) and **after** (head) system, workflow or dataflow as Archify diagrams (every graph is Archify; read
     ~/.agents/skills/archify/SKILL.md and run its finalize; use the repo's zero-token generator where it has one, for example baron's
     `pnpm ui:graph` for screens). Save the rendered `.svg` files and list them in the manifest's `design.diagrams` with their sha256. Check each
     diagram by its finalize receipt, file size and contents, never by looking at it. The review page reuses these diagrams and your verdict; it draws none of its own.
   - Report design Must-Fix items with the same `file:line` rule: boundary leaks, wrong ownership, a broken or missing step in the flow,
     a second source of truth, an unhandled failure path. Each is a `mustFix` item with `"design": "<what>"`.
<!-- design:end -->
<!-- ui:start -->
7. UI evidence is yours to capture. Earlier screenshots may guide you, but they do not replace your own:
   - For each affected scenario, capture a **before** screenshot at the base `<base sha>` and an **after** screenshot at `{{HEAD}}`,
     at a named viewport (width × height). Open and inspect every screenshot yourself.
   - Capture at **three named widths** (for example phone 390, tablet 834, desktop 1440) and write the visual verdict
     `ui.visual`: `widths` (the three `{ name, width }`) and `hierarchy`, `spacing`, `clipping`, `consistency`, `accessibility`,
     each `{ "result": "pass" | "fail", "note": "what you checked" }`. A `fail` is a Must-Fix: verdict `must-fix` and a
     Must-Fix item with `"visual": "<criterion>"`.
   - Draw the affected screen-flow graph (entry, navigation, states, exits) as an Archify diagram (every graph is Archify; read
     ~/.agents/skills/archify/SKILL.md, run its finalize, and save the rendered `.svg` it produces), captured against `{{HEAD}}`.
   - Check golden coverage for the changed screens: `covered`, `added` (by the PR), `missing`, or `not-applicable`.
   - Missing captures, a missing visual verdict or a missing flow review mean the review is incomplete. Report it that way; do not approve.
<!-- ui:end -->

## Verdict

Put Must-Fix items first, each with file:line, what is wrong and how you saw it. Then either:
- `must-fix` with the list, or
- `approve` when nothing must be fixed.
Every Should-Fix item carries a priority `P0`..`P3`; they are filed as issues after the owner's Merge and never reopen review.

Write `review-manifest.json` (version 2, `round: {{ROUND}}`, `kind: "{{KIND}}"`) in your worktree; the schema is
`templates/review-manifest.schema.md` in the god-review-gates skill. Hash every evidence file with `shasum -a 256`.
Then report through `worker_done` with `--report-path <manifest>`.
