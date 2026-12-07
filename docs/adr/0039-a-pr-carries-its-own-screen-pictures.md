---
status: accepted
date: 2026-12-07
decided-by: owner (grill #838, round 1, 7 Dec 2026: accepted Q2 A, picked Q1 B, accepted Q3 A)
---

# A PR carries its own screen pictures; only the screens its diff reaches are re-shot

**Context.** The review page's Screens part should show whenever a PR changes what users see, judged by pictures, and each repo keeps a screen atlas of approved pictures that updates on every merge (sf#838). Until now the approved pictures (baseline) were promoted at merge by `libexec/ui_baseline.py`, called only from `libexec/ship-merge`, which sf#782 retires; only baron had a baseline.

**Decision.**
- **The PR carries its pictures (Q2 A).** The implementor regenerates the baseline pictures of the screens the PR changes on its head and commits them in the PR. A check fails when the committed pictures do not match what the head renders. On the review page, before is main's picture and after is the PR's. Merge does nothing special: `gh pr merge` lands the pictures with the code, so what the owner saw is what merges.
- **Only reached screens are re-shot (Q1 B).** A PR re-shoots only the screens the repo's screen map says its diff can reach (baron's `affected-screens.mjs` model: entry import closure, `files` and `runtime` globs), and every screen when the map cannot tell (a config or lockfile change, a changed source file no screen claims). The Screens part shows when at least one re-shot picture differs from main's.
- **Work split (Q3 A).** sf#838 is the parent; the web kit (baron first), the Flutter kit (paino first), the atlas on the review page, one roll-out ticket per further repo, the system graphs, and the Lens table with ship order are separate tickets.

**Rejected.**
- Re-shooting every screen on every PR (Q1 A): the safest proof, not picked; the map's "cannot tell means everything" rule covers the gaps baron's first trial showed.
- Keeping file-name globs as the gate (Q1 C): it misses shared helpers, data files and animation drivers.
- Merge promotion by the dispatcher (Q2 B, today's `ui_baseline.py` moved into `dispatcher/merge.py`): a step that can promote pictures the owner did not see, and one more thing at merge.
- A follow-up commit on main after merge (Q2 C): main briefly disagrees with its pictures.
- One big ticket or two tracks (Q3 B, C).

**Consequence.** `libexec/ui_baseline.py` and the merge promotion in `ship-merge` retire with sf#782; nothing moves to `dispatcher/merge.py`. Pictures must be made the same way on every machine (round 2 settles where).
