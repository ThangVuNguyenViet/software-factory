# Build, verify, review

## Build

- Branch from fresh main, one goal per branch, merge the same day. Continue the open PR that already carries the ticket.
- Reuse before building: find the mechanism the repo already has before designing one.
- Types first (`principle-type-system-discipline`): parse external data at the edge, brand ids, exhaust variants. Guards sit at
  the boundary, business logic stays pure (`principle-boundary-discipline`).
- Delete before adding (`principle-subtract-before-you-add`); move every caller to a new API and delete the old one in the same
  wave (`principle-migrate-callers-then-delete-legacy-apis`).
- Database changes expand then contract: no drop, rename or new NOT NULL column in one step (run as its own step, see [ship](ship-and-observe.md#ship)).
- Push over polling: wake on the event; keep a timed check only for retries and what a restart left behind.
- UI: one owner screen per concept; check the whole screen flow still has no dead ends when a screen is added.
- Commit only after reading each check's exit code; never pipe a check into `tail` and chain the commit behind it.

## Verify

Run the checks for what the diff reaches, in this order of cost:

1. Lint of changed files only (new findings fail; old ones are counted, never re-suppressed wholesale).
2. Typecheck and the tests the change reaches (`vitest --changed`, `flutter test` of touched packages).
3. Migration check (expand then contract).
4. The user flow, driven end to end on a throwaway database with recorded model calls, no network.
5. Screens at desktop (1440), tablet (820) and phone (375) width; look at the screenshots before calling it done.

Test rules that held up:

- Test at the cheapest layer that can catch the bug; assert what users observe, not copy, prompts or constants
  (`principle-test-behavior-not-implementation`).
- Tests that assert a time budget under 10 s are tagged `perf` and run alone in a slow tier; hang guards may stay in the fast tier.
- Goldens are one platform-free set, never skipped, compared with a measured pixel allowance.
- A known failure is listed with its issue and must keep failing until fixed; delete the entry in the PR that fixes it.
- Money, trials, credits and other state machines get a formal model (`create-formal-verification-skill`, `statechart`) plus
  replay tests on a real database.
- A failure that is red on main too is not this change's: say so in the PR and move on.

## Review

- Non-trivial work gets a fresh read-only reviewer with none of the build history, given the diff and the check output.
  Fix what holds up.
- Non-trivial code also gets `thermo-nuclear-code-quality-review`; a bad pattern it finds becomes a lint rule (`correct`) so it
  cannot spread.
- Unsure what a small diff breaks elsewhere: `blast-radius`. Input handling, auth, secrets, new dependencies:
  `security-and-hardening`.
- `visual-review` builds the owner's page (before/after screens, screen graph, structure diffs) beside the merge, not as a gate.
