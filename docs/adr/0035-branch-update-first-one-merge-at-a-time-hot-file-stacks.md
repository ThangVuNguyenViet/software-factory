# 0035. GitHub's branch update before the implementor, one approved merge at a time per repo, GOD stacks PRs on a hot file

Date: 2026-12-07. Decided by: the owner, on the sf#758 grill ("agree on these recommendations: (3) code tries GitHub's branch update
first, the implementor only for a real overlap, approved merges one at a time oldest first; (4) GOD stacks newer PRs on older ones when
3+ open PRs touch the same file, his judgement recorded with a reason"). Amends the merge-conflict path of ADR 0031 and the "no rule in
code" line on hot shared files of ADR 0028.

## Decision

1. **Branch update first.** When the pre-merge check sees a conflict, or an approved merge fails with a conflict or an out-of-date
   branch, the dispatcher first asks GitHub to update the PR's branch with main (`PUT /pulls/<n>/update-branch`, never pinned to a head),
   once per head. Updated: the PR stays at the merge gate; the next tick reads the new head (its own change, the patch-id, is the
   same, so nothing is reviewed again) and merges it when the owner said Merge. GitHub says the merge conflicts: that is a real overlap,
   and the PR goes back to its implementor as before (ADR 0031). Any other failure takes the old path. The update is asynchronous, so a
   tick that still reads the old head waits one more tick before the old path. Where the update helps: a branch GitHub refuses as out of
   date, and a conflict read that is stale (GitHub's mergeable state was computed against an older main). For a conflict GitHub has
   computed against today's main the update answers the same conflict; the call then only confirms the overlap (critic, PR #785).
2. **One approved merge at a time per repo, oldest first.** A tick merges at most one PR per repo. When several approved PRs in a repo
   wait at the merge gate, the one opened first (the lowest PR number) merges first; the others say "merges after PR #n" and are looked
   at again next tick, when GitHub has seen main move. An older PR that cannot merge first never holds a newer one up: one that waits on
   another ticket (stacked on it or blocked by it), one stopped or held,
   or one whose merge failed three times and waits on the owner. Docs-only PRs need no approval and keep only the one-per-tick
   limit.
3. **GOD stacks PRs that share a hot file.** On a full tick the dispatcher lists, per repo, every file that three or more open task PRs
   change. Each new group (its file and its PRs) is put to GOD's judgement once (the same cheap model and one-call shape as the intake's
   routing check, audit A4), with the PRs' titles, steps and files. The answer names which newer PRs stack on which older one and why;
   code refuses a pair that stacks an older PR on a newer one or stacks a PR past verify (its review page is the owner's), links the rest as blocked-by
   edges (ADR 0028, 0030), and records every judgement with its reason and the facts it saw in `<state>/stacks.jsonl`. The stack then runs
   as any other: the newer build starts on, or merges in, the older PR's branch once it is ready, and merges after it. A model that gives
   no answer judges nothing; the next full tick asks again. GitHub lists at most 100 files per PR and 200 open PRs per repo here.

## Why

A conflict hand-back costs a build round with a warm or fresh implementor; when the PR only needs main merged in, GitHub does it in one
call, and whether the overlap is real is GitHub's answer, not a guess. Merging every approved PR of a repo in one tick makes each later one
stale against the main the tick just moved. When three or more open PRs change one file, the later ones are likely to overlap; stacking
them early moves the merge into the build, where the implementor does it once (ADR 0031's context: `bin/dispatch` had 77 commits in 7
days).

## Rejected

- Always handing a conflict to the implementor (today): a build round for what GitHub can do in one call.
- Merging every approved PR in one tick: each merge makes the next one stale.
- A fixed rule in code that stacks every hot-file PR: two PRs on one file are often independent; it is a judgement, recorded with its
  reason so the owner can correct it.
