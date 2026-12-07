# 0028: Stacked PRs; a blocked ticket starts when its blocker is ready

Date: 2026-12-06. Status: accepted. Amends ADR 0024 ("one implementor per ticket, branched from main").

## Context

/to-tickets writes a "Blocked by" section on each ticket, or GitHub's native blocked-by links. Until now the dispatcher ignored both: every approved ticket started at once, branched from main, with its PR based on main. Two parallel carehub tickets each added a drizzle migration from the same main (carehub#1181 / PR #1185). Their snapshot, journal and schema conflicted, and the conflict reached the owner. The owner (6 Dec 2026): "PRs should be stackable"; "once a PR is ready, the work that needs it is auto-dispatched"; "work is never blocked because I haven't merged".

## Decision

- **Edges are facts.** They come from GitHub's blocked-by links and the issue's "Blocked by" section together (`dispatcher/stack.py`; sf#778: reading the section only when there were no links let a build start before a blocker the section named). A ticket filed under a parent (`file-change --parent`) states its edges, `--blocked-by #N` or `--blocked-by none`, so a series' order never lives only in its design doc (sf#778: paino#177). A ticket with an open blocker that is not ready waits, and the tick says on what. A task waiting on a blocker is looked at again when that blocker changes, because the blocker's state is part of the change gate's fingerprint.
- **Ready, not merged.** Ready means the blocker is at the merge gate (its PR is verified or judged small, and its review page is built) or done. The blocked ticket's implementor then starts in that tick:
  - on the blocker's branch (`worker-start --base-branch origin/<branch>`);
  - its PR is based on that branch;
  - its review page shows the diff against the base, and system.md names what it sits on.
  - Several tickets may stack on one blocker.
- **The stack keeps itself current, with no owner attention:**
  - When the base PR merges, the PR above is retargeted to main (`gh pr edit --base main`), and its implementor is told to merge main.
  - When the base's head moves (a Send back, a CI fix), the implementor above is told to merge the new base, once per head.
  - Conflicts are the implementor's job (AGENTS.md; the merge-conflict path of 6 Dec 2026).
- **The owner merges bottom-up.** His Merge on a PR whose base is still open stands. The tick says "merge that one first" and runs the merge once the base has merged and the PR has been retargeted.
- **Hot shared files** (migrations and their journals, lockfiles, generated schema, i18n bundles) are a judgement for the design session. It decides whether two tickets touching them get a blocking edge or fold into one, and writes that in "Blocked by". There is no rule in code.

## Consequences

- No migration-on-migration conflicts between tickets the design session ordered.
- One more GitHub read per blocked build start and per stacked task per tick.
- A blocker in another repo, or one that is not a factory task yet, holds the ticket until it closes.
- Tests: `tests/test_dispatch_stack.py`, plus a live two-ticket stack, reported in the go/no-go report.
