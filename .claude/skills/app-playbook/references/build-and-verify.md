# Build, check, use, review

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
- Merge main, run the checks, commit, push and open the pull request as separate steps, each one's result read. Before merging, `git diff --stat origin/main...HEAD` shows what you expect; name the head commit in the merge (`--match-head-commit`, or `sha` in the API); read "merged" back.
- Read the open pull requests and fetch main before building and again before pushing: with several threads, somebody may have done it.

## Verify

Checks keep old faults away. They never show that something works for a person. Run what the diff reaches, in this order of cost:

1. Lint of changed files only (new findings fail; old ones are counted, never re-suppressed wholesale).
2. Typecheck and the tests the change reaches (`vitest --changed`, `flutter test` of touched packages).
3. Migration check (expand then contract).
4. One short smoke run: the app opens and its main screens load.

Test rules that held up:

- No new test is a normal result. Keep one for money, private data, security, lost work, or a likely fault nothing else would catch.
- Test at the cheapest layer that can catch the bug; assert what users observe, not copy, prompts or constants
  (`principle-test-behavior-not-implementation`).
- Tests that assert a time budget under 10 s are tagged `perf` and run alone in a slow tier; hang guards may stay in the fast tier.
- Goldens are one platform-free set, never skipped, compared with a measured pixel allowance.
- A known failure is listed with its issue and must keep failing until fixed; delete the entry in the PR that fixes it.
- Money, trials, credits and other state machines get a formal model (`create-formal-verification-skill`, `statechart`) plus
  replay tests on a real database.
- A failure that is red on main too is not this change's: say so in the PR and move on.

## Use it

Everyday checks and a full pass are different jobs:

- **After each change:** use only what the change touches, in the app run from main, starting from a saved state at that step. Do not repeat setup or build an installer.
  Add one try to break it. A smaller model presses, never the builder, and a fresh one judges about ten pictures. First measured run: 12 minutes and 0.35 million tokens, against 45 minutes and 1.78 million for a whole path.
- **Before a release or before sharing a build:** the whole path from an empty start, on the installer people will get.
- **As soon as a change lands and is checked:** have it ready for the owner to try, with one line on what is new and where to press. Do not wait for a batch.

An agent that did not build it opens the app from the commit that ships and is the person it is for.

- It is told who it is and what it wants, not where to press. By hand, with real AI; test accounts where a message goes out.
- Before a press it says what it expects. After the press it opens the picture at full size and compares, before the next one. Commands may do the pressing; text read from the page is not looking.
- Screen control of the whole computer is for what those pictures cannot show: other windows, system prompts, a page inside the app.
- It also tries empty, slow, failed, closed halfway, the way back (undo, an old button), and a narrow window.
- A real person who has never seen the app counts for more than any agent. Get one as early as you can.

The report, one line per goal: who and what for, reached or not, **the picture opened that shows it**, and what looked odd. "Nothing odd" is a claim too. It ends with how many pictures were opened, what was made up
(a stand-in, a replayed answer) and what was not tried. Then a fresh agent gets only the goals and the pictures, no history and no code, and says what a person would misread or find untrue. The one who passes it on opens every picture, then repeats one goal of their own choosing in the app. If it differs, the report is void.

Keep what `create-verification-skill` makes for opening, health check, pressing, evidence and cleanup, and leave out any script that says a feature works. The run gets the goal only; the map's steps are for getting unstuck, and the report says when they were used.

## Review

- Non-trivial work gets a fresh read-only reviewer with none of the build history, given the diff and the check output.
  Fix what holds up.
- Non-trivial code also gets `thermo-nuclear-code-quality-review`; a bad pattern it finds becomes a lint rule (`correct`) so it
  cannot spread.
- Unsure what a small diff breaks elsewhere: `blast-radius`. Input handling, auth, secrets, new dependencies:
  `security-and-hardening`.
- For an action that cannot be undone, list every way into it: undo, retry, restart, an old button, two at once.
- Real pictures of what changed go in the reply. `visual-review` builds a full page only when the owner asks for one.
