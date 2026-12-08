# 0044. A stacked PR takes main only through its base; a task is done when its own change is on main

Date: 2026-12-08. Decided by: the owner, on the sf#873 grill page (accepted every round-1 recommendation, 8 Dec 2026). Amends ADR 0028
(stacked PRs) and the "merge origin/main before worker-done" line of `sdlc/WORKFLOW.md` step 8 for stacked PRs.

## Context

PR #688 (#679, a small weekly-page change) sat on PR #663's open branch. Its implementor merged main into it, as the workflow tells every
builder, while #663's branch stayed behind main. GitHub diffs a PR against its base, so eight PRs already on main showed as #688's diff:
+4,513 / -4,593. It was judged small, merged with "Review: none", and merged into #663's branch, not main; #679 closed while its code was off
main (rescued by the 8 Dec rescope; #663 still open). Facts: `docs/research/stacked-pr-own-change.md`.

## Decision

1. **Stacking stays** (ADR 0028: "work is never blocked because I haven't merged"). A stacked branch never merges main itself while its
   base is open. When main moves, the dispatcher updates the base with main first (GitHub's branch update, as ADR 0035) and then tells the
   implementor above to merge its base (the existing `rebase` upkeep). After the retarget to main it merges main as any PR.
2. **A merge into another branch is not the task's merge.** A stacked PR merges only after it is retargeted to main. When one merges into
   another branch anyway, the dispatcher keeps the task open (reopens the issue), says which branch holds the change and which PR must merge,
   and closes the task when the change is on main.
3. **Scope-bleed checks, from git facts**: the own-change check (files in the PR's diff against its base that none of its own commits touch)
   and the foreign-merge check (a merge commit bringing in an open PR branch other than its own base).
4. **Where they bite**: `dispatch worker-done` refuses a PR with bleed, naming the files and the fix; `sdlc check --gate merge` and
   `critic-decide` warn, and `critic-decide` sizes the PR from its own change. The merge itself is never blocked (owner, 3 Dec 2026).

## Rejected

- Waiting for the base to merge before building (the issue's first proposal): undoes ADR 0028 and ADR 0035's hot-file stacks.
- Rebasing and force-pushing the stacked branch: rewrites branches other sessions and review pages hold.
- A size check against the design doc: docs name modules, not files, so it would guess.
- A warning only at worker-done: the wrong review page and wrong critic size are made at that moment.
- Blocking the merge: the owner decided on 3 Dec that nothing blocks a merge.
