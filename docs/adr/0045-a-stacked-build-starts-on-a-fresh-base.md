# 0045. A stacked build starts on a fresh base

Date: 2026-12-08. Decided by: the owner, on the sf#896 grill page (accepted Q1 A, Q2 A, Q3 A, 8 Dec 2026). Amends ADR 0028 (where a
stacked build starts) and completes ADR 0044 decision 1 ("the dispatcher updates the base with main first") for the moment a stacked
build starts.

## Context

PR #795 (#698) was built on #697's branch (PR #781) because its issue said "Blocked by #697". That branch last took main at 03:58 UTC on
7 Dec; #736, which edits `bin/critic-decide` like #698, was on main before #698's build started at 04:45. The build was written against
the old file, so the clash showed only after the owner's Merge (05:56), and the PR merged 29 hours after it. Replaying #698's change on main
at build start gives the same clash: it was real, and the stale base caused it. Facts: `docs/research/stack-without-file-overlap-896.md`.

## Decision

1. **Keep stacking, on a fresh base.** Right before a stacked build starts (a new build, or a running build told to stack), the dispatcher
   asks GitHub to merge main into the blocker's branch (`update-branch`, as ADR 0035) and starts the build only once that branch has every
   main commit. A clash there is the blocker's: it goes to the blocker's implementor as any conflict, and the stacked build waits for it.
2. **No local merge of main by the dispatcher** (the issue's second fix): GitHub's branch update already does the clean case (ADR 0035),
   and #795's clash was real. A replay test of #795 keeps it so.
3. **A handed-back worker that sits** (8 Dec: about 24 hours with no commit) is a separate ticket, not this one.

## Rejected

- Stack only when the blocker's PR changes a file the ticket's issue names (the issue's proposal): it guesses from issue text, and sf#802
  needs a file its blocker adds without sharing one.
- An edge kind chosen at filing ("builds on" vs "after"): fine later if runtime-only waits turn out common; not needed to stop this failure.
- A local `git merge` of main before every Merge page: would not have saved #795, and a clean textual merge hid a test #755 broke.

## Checked

`docs/models/stack-start/StackStart.tla`: `today.cfg` breaks "a stacked PR goes back to its implementor only for a main change made after
its build started" in 5 steps; `proposed.cfg` holds it (at most 2 main changes; 38 and 32 states).
