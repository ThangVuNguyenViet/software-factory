# 0047: A remote worker reads a read-only wiki copy, placement refuses a machine missing a GOD path, and a post-red skip is a flag

Date: 2026-12-07. Status: accepted. Owner (grill of sf#780, rounds 1 and 2, 7 Dec 2026): accepted Q1 A, Q2 A, Q4 A, Q5 A, Q6 A, Q7 B; picked Q3 C over the recommended A. The last round (Approve spec) was taken by the design session on 9 Dec 2026 under the owner's rule of 8 Dec 2026 (GOD memory e158): software-factory work never waits on him.

## Context

Leftovers of #759 (retro of Braise-Lab/paino#173), not built in #697 (PR #781). A worker placed on brother-vm got a brief naming `/Users/vietthangvunguyen/.orca/bots/god/wiki/owner-preferences.md`, which does not exist there; the critic manifest of paino PR #180 could not be verified on brother-vm because `review-gate.mjs` was missing; paino's guide-hand goldens skip on the Mac because only `linux/` goldens exist; and a test loosened after its red commit (paino b7fe368) went unflagged.

## Decision

1. **Wiki copy (Q1 A).** Housekeeping's sync (`dispatcher.yaml` `sync:`) copies `~/.orca/bots/god/wiki` to the same path on every other machine, read-only. The brief names the pages with `~`, so it is identical wherever the worker lands. The wiki is written on the Mac only: `god-wiki add` and `supersede` refuse on another machine. The GOD-path check stops treating `wiki` as Mac-only.
2. **Placement refuses a machine missing GOD's tools (Q2 A).** Only two kinds of `sf-install --check` line close a machine: a missing GOD path and GOD's worker tools differing from `god/worker`. Other drift (an old checkout, a hook) never holds work. Placement reads the last housekeeping result kept in state, not a fresh ssh per start.
3. **A post-red skip is a flag, not a block (Q4 A).** `bin/dispatch test-evidence` flags a test that gains `skip`, `only` or `xfail` in a commit after the red commit, naming the commit; the critic's Bent to pass names the flag. Legitimate skips (benchmark pieces not fetched) exist, so it is judged, never automatic (in line with ADR 0034: catches become code where they are facts).
4. **paino: one platform-free set of goldens (Q3 C, Q5 A, Q6 A, Q7 B).** Owner: "I believe in the https://pub.dev/packages/flutter_test_goldens package there is a golden brick fonts that's better than the alchemist one. also having real font loaded was against best practices for golden, so let's remove those part as well". Text fonts become golden bricks; Material Icons and Bravura stay real glyphs (they are the picture); one set passes on the Mac and Linux with a small, measured pixel tolerance; `tools/test_all.sh` fails when any golden test reports skipped. paino records this in its own docs.

## Rejected

- Q1 B (inline the pages in the brief): the wiki only grows. Q1 C (copy at placement): a second copy path beside the sync that already runs.
- Q2 B (any drift line): would hold work for an old checkout. Q2 C (per role): every role reads the same tools through AGENTS.md.
- Q3 A (no skip, record per platform): every look change would need a recording run on both machines. Q3 B (Linux CI): paino has no test CI and runner fonts can differ.
- Q4 B (hard fail): sends back legitimate skips. Q4 C (rubric text only): the rubric already says it; what was missing was the fact.
- Q5 B, C (icons, Bravura as bricks): a wrong icon or clef is what those goldens exist to catch.
- Q6 B (exact, Linux only): brings back the Mac skip.
- Q7 A (no rule): small PRs without a critic would not see the Q4 flag.
