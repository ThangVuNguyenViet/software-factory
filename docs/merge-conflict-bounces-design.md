# The critic cap is per PR: a conflict fix gets no new critic (sf#736)

Size: small, one ticket, built from this doc. Research: `docs/research/merge-conflict-loops-261207.md`.

## Why

PR #669 (retro #662) was approved once and sent back three times for a conflict with main. Each conflict fix got a full fresh critic,
20 to 40 minutes each, and in that window other approved PRs on the same files merged, so it conflicted again. Spend went from $5 to $16.

The owner's rule was already one critic per PR, plus at most one second critic on a Must-Fix diff. The code keys the cap per PR **head**
(`critic-decisions.json["<pr>@<head>"]`), and the conflict hand-back tells the worker to "run critic-decide for the new head". So every
conflict fix was a new critic decision.

## Decisions (owner, 7 Dec 2026, in his words)

- "the cap IS PER PR." One critic per PR, whatever its heads; the second and last critic stays as it is (`--fix-of`, screen, tenant
  access or money only).
- "we approve, that PR is marked as approved, then either it's merged or if it got conflicts, the warm worker fixes it. it's that simple"
  - No cap on conflict hand-backs, no page to the owner, no merge ordering, no script merges of main (grill q1 E, q2 C).
  - A conflict fix gets no critic: the warm worker merges main, resolves, runs the tests, pushes, and the PR merges on the owner's
    standing Merge (grill q3 B).
- Rejected: the retro's page after 2 hand-backs (conflicts are never the owner's), merge-queue ordering of overlapping PRs, a scoped
  critic on each resolution. They answered a loop the per-head cap created.

## What changes

1. `bin/critic-decide`: the record for the first decision is keyed per PR. A `--decision` on a PR that already has a recorded decision
   (any head) starts no critic and prints that the PR already had its one critic decision; the PR's newest record keeps its decision so
   verify reads it. `--fix-of` keeps its rule (one second and last critic, keyed per PR already).
2. `dispatcher/workers.py` `CONFLICT_MSG`: drop "run critic-decide for the new head"; say no critic runs on a conflict fix (the PR's
   critic cap is per PR), then `bin/dispatch worker-done ... --role build --pr <n> --review-page <recorded page>`.
3. Dispatcher verify of a conflict-fix head: it does not wait for a new critic decision. `dispatcher/prs.py` already falls back to the
   newest record for the PR; `dispatcher/steps.py` (verify) must treat that record as covering the new head, and never send
   `critic-decide` to the worker for a head reached by a conflict hand-back. The tests still run on the new head.
4. Docs that say "one critic per head": the `critic-decide` docstring, the managed AGENTS.md block (`sdlc/merge-checks.json`, synced),
   `sdlc/WORKFLOW.md` step text: "one critic per PR".

## Interfaces and seams

```python
# bin/critic-decide
def prior_decision(ledger: dict, pr: str) -> dict | None:   # newest record for "<owner/repo#n>" at any head
# record key stays "<pr>@<head>"; a second --decision on the PR records {"decision": prior, "reuse": "<first head>"} and starts nothing
```

```python
# dispatcher/workers.py
CONFLICT_MSG  # no critic-decide line; "no critic: one critic per PR (owner, 7 Dec 2026)"
```

## Test plan (red first)

- `tests/test_critic_decide.py`: a PR with a `big` decision at head A; `--decision big` at head B starts no critic, exit 0, record
  reuses A's decision. A different PR still starts its critic.
- `tests/test_dispatch_merge.py`: a conflict hand-back (merge-gate -> build, `CONFLICT_NOTE`), worker pushes head B, worker-done: the
  task goes verify -> merge-gate with no `critic-decide` sent and no critic started, and merges on the standing Merge. Two hand-backs in
  a row start no critic either.
- `tests/test_workers*.py`: `conflict_message` contains no `critic-decide`.
- Verification: no user-facing flow changes, so no verify run; no formal model needed beyond the Today statechart (the loop is the
  same; only its slow step goes).

## Out of scope

Merge ordering, script merges of main, a hand-back cap or page, stack upkeep changes.
