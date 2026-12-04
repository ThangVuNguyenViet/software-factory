# Red Queen spike: what to borrow for owner gates

Ticket: ThangVuNguyenViet/software-factory#511 (spec #509, ticket 1). Words follow `GLOSSARY.md` on branch `god-dispatcher-spec`. Red Queen 0.10.1 (`f34015c`), cloned to `~/tmp/red-queen`, `npm ci`, `npm run build`, 38 e2e and queue tests pass. Links below are to that commit: `https://github.com/odyth/red-queen/blob/f34015c/`.

## Answer

Does a prototype step with screenshots fit Red Queen's phase and human-gate model? **Yes for the shape, no for enforcement.**

- **Shape fits.** A phase is `automated` (runs a skill) or `human-gate` (nobody runs). A prototype step is an automated phase followed by a human-gate phase. I wrote the dispatcher's whole pipeline as eight phases (grill, prototype, build, verify, merge, plus one gate after each owner step, plus `blocked`) and ran it through Red Queen's own `validatePhaseGraph`: no errors, no warnings. A gate declared with `assignTo: ai` is rejected.
- **Screenshots are not a concept.** There is no phase field for artifacts. The only image path is `redqueen issue attachments` (tracker attachments a worker may read, `src/cli/issue.ts`). A prototype phase would post the screenshots itself; the card is ours anyway (ADR 0012).
- **Enforcement does not fit ADR 0001.** A gate is the phase label `rq:phase:<name>` on the GitHub issue ([`labels.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/integrations/github-issues/labels.ts)). It means only "Red Queen dispatches nothing for this label". Whoever sets the next label passes it: a person, or a worker running `redqueen issue set-phase <id> <phase>`, which checks only that the phase exists in the graph ([`issue.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/cli/issue.ts)). No approval record, no check that a worker did not move the issue past a gate. That is exactly how GOD skipped the grill (prose rule, nothing refuses). `move()` in our `ledger.py` must refuse; Red Queen does not.
- **Cost of lifting code.** TypeScript, with its own SQLite queue, dashboard and `claude -p` worker (`spawn(options.bin, …)` in `worker.ts`). Nothing runs unmodified (ADR 0017). Copy designs, not files.

## How gates and reconciliation are coded

| Concern | Where | What it does |
|---|---|---|
| Phase declaration | [`config.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/config.ts) `PhaseDefinitionSchema` | strict zod schema: `name, label, type, skill, next, onFail, rework, maxIterations, escalateTo, assignTo, requiresPr, requiresSpec` |
| Graph check at load | `validatePhaseGraph` (same file) | errors: duplicate names, automated without skill, gate not `assignTo: human`, dangling `next/onFail/rework/escalateTo` (with "did you mean"); warnings: orphan phases, `escalateTo` that can never fire |
| Default pipeline | [`defaults.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/defaults.ts) | 110 lines: spec, gate, code, review, test, gate, plus feedback and blocked loops |
| Gate at dispatch | [`orchestrator.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/orchestrator.ts) `processTask` | a task for a `human-gate` phase is marked complete and skipped, no worker |
| Rework loop | `rework` on a gate, `onFail` + `maxIterations` + `escalateTo` on automated phases | human sends back to `rework`; failed checks go to `onFail`, after N rounds to `escalateTo` (a gate), so loops end at a person |
| Required input | `requiresSpec`, `guardRequiresSpec` | a phase may not start without its artifact, else the ticket is kicked back; "deterministic backstop for the LLM check" |
| Reconciliation | [`reconciler.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/reconciler.ts) | each poll: for every automated phase list tracker issues with that label, enqueue a task unless one is open, the phase is exhausted, or the merge was already processed. Tracker is the truth, local SQLite is a cache |
| Crash recovery | `performCrashRecovery` | on start, every `working` task goes back to `ready` |
| Drift | `checkPhaseDrift` | if a person moves the label while a worker runs, wait a grace period (so a worker's own `set-phase` is not mistaken), then abort the worker and follow the new phase |
| Pending transition | [`phase-transition.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/phase-transition.ts) | a handoff is recorded locally first, then applied to the tracker with retries and back-off; a tracker move meanwhile cancels it |
| Gate arrival | `reconciler.ts`, `claimPhaseTask(..., leavingGate)` | leaving a gate resets iteration counters |

## Copy, adapt, skip

Copy (as designs, into `dispatcher/`):

1. **Phase list with typed `next` / `rework` / `onFail` / `escalateTo`** ([`config.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/config.ts)). Validate at load, as `validatePhaseGraph` does, including the "did you mean" message; `bin/dispatch doctor` runs it.
2. **Reconcile from the tracker every tick, queue as cache** ([`reconciler.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/core/reconciler.ts)). Fits ADR 0002 and the 10-minute launchd tick: no in-memory state to lose.
3. **Rework loop with a cap that ends at a gate** (`maxIterations` + `escalateTo`).
4. **Requires-artifact guard** (`requiresSpec`): `verify` requires a PR, `prototype` gate requires a preview link, else bounce back.
5. **Drift grace** (`checkPhaseDrift`): needed for ADR 0004, where a warm worker may finish its own step as the dispatcher reads the label.
6. **Tests with an in-memory tracker and a fake worker runner** ([`src/__tests__/fakes/`](https://github.com/odyth/red-queen/tree/f34015c/src/__tests__/fakes), [`e2e/full-loop.test.ts`](https://github.com/odyth/red-queen/blob/f34015c/src/__tests__/e2e/full-loop.test.ts)): same idea as our fake `gh` / fake `orca` on `PATH`.

Adapt: **gate approval.** Red Queen's gate is a label anyone can move. Ours is two things: the step label and an `approved:<gate>` label backed by an answer comment (spec `Task.approvals`). `move()` refuses past a gate without it, and a worker has no write path to the step label (only `bin/dispatch` does).

Skip: dashboard (R7, Orca cards instead), webhook server and Jira adapter, `claude` / `codex` spawn and skill prompts (R4), per-phase `agent/model/effort`, cost tracking, SQLite queue (the ledger is the issue; ADR 0002), the `skipSpecReviewIfReady` shortcut (the owner wants every gate; small tasks use one confirm round, ADR 0013).

## Recommended `dispatcher.yaml` shape

Add a `steps:` list beside the keys already in the spec. Same names and fields as Red Queen, in our words (`step`, `owner-gate`), with `gate` being the one new rule.

```yaml
steps:
  - { name: grill,     kind: worker, role: grill,     next: grill-gate }
  - { name: grill-gate,     kind: owner-gate, gate: grill,     next: prototype, rework: grill }
  - { name: prototype, kind: worker, role: prototype, when: ui, requires: [issue-spec], next: prototype-gate }
  - { name: prototype-gate, kind: owner-gate, gate: prototype, when: ui, requires: [preview-link], next: build, rework: prototype }
  - { name: build,     kind: worker, role: build,     requires: [issue-spec], next: verify }
  - { name: verify,    kind: worker, role: verifier,  requires: [pr], on_fail: build, max_rounds: 3, escalate_to: merge-gate, next: merge-gate }
  - { name: merge-gate,     kind: owner-gate, gate: merge,     requires: [pr, review-page], next: done, rework: build }
```

Rules the loader enforces (all Red Queen's checks, plus two):

- every `next`, `rework`, `on_fail`, `escalate_to` names a step or `done`; no duplicates; a `worker` step has a `role`;
- an `owner-gate` step runs no worker and has a `gate` from the three in ADR 0001;
- **new:** `next` out of an `owner-gate` is taken only when `approved:<gate>` is on the issue (refused otherwise);
- **new:** `when: ui` skips both prototype steps unless the task has the `ui` label, so the graph stays one list.

This replaces the `Step` literal in `ledger.py` with names read from YAML; the label `step:<name>` stays. Open for ticket 2: whether `requires` names are a fixed set (`pr`, `issue-spec`, `preview-link`, `review-page`) checked by `steps.py`. I would fix the set.

Evidence: graph run via `/tmp/rq-phases.mjs` against `dist/core/config.js`; e2e and queue tests via `npx vitest --run`.
