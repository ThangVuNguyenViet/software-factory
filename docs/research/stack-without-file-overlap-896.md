# sf#896: why PR #795 went back to build after the owner's Merge (facts, 8 Dec 2026)

Gathered by the sf#896 design session from git, GitHub and the issue's state comments. Commands are listed so anyone can redo them.

## Timeline (UTC)

| When | What | Source |
| --- | --- | --- |
| 6 Dec 19:22 | #698 approved, waits on #697 ("Blocked by #697") | #698 comments |
| 7 Dec 03:58 | #697's branch last took main (merge `887091e`); main did not yet have #736 | `git log 887091e` |
| 7 Dec, before 04:45 | #736 (`2d4c6c8`, edits `bin/critic-decide`) is on main | `git merge-base --is-ancestor 2d4c6c8 9bafa15` |
| 7 Dec 04:45 | #698's build starts stacked on #697's branch (PR #781), which lacks #736 | #698 labels, `stack-on` artifact |
| 7 Dec 04:56 | PR #795 up, base `#781`'s branch; critic small | state comment |
| 7 Dec 05:22 | Owner clicks Merge | `approved:merge` |
| 7 Dec 05:39 | PR #781 merges; #795 retargeted to main | PR #781 |
| 7 Dec 05:56 | Pre-merge check: GitHub's branch update says the merge conflicts; task goes merge-gate -> build | state comment |
| 8 Dec 05:44 | The implementor rebases on main and fixes a test that main's #755 rule broke (`339104e`) | git |
| 8 Dec 09:56-09:57 | build done -> verify ("conflict fix: nothing changed, no critic") -> merged | state comments |

## Findings

1. **The conflict was real, and the stack caused it.** `git merge-tree 45a001b 0ed2c80` (main at the hand-back vs the PR head) conflicts in
   `bin/critic-decide`. The only main change to that file since the PR's base is #736, which was already on main when the build started.
   #698's own diff replayed on main at build start (`git merge-tree --merge-base 887091e 9bafa15 0ed2c80`) conflicts the same way: an
   implementor starting from main, or from #697's branch brought up to date with main, would have written its change on top of #736 and met
   no conflict at 05:56 (main changed nothing else in that file between 04:45 and 05:56).
2. **The issue's second fix is already in place.** Since 7 Dec (ADR 0035) the dispatcher asks GitHub to merge main into the PR before any
   hand-back; GitHub answered "the merge conflicts", so a script merge would have stopped at the same conflict.
3. **A merge with no worker would have hidden a break.** After the rebase the implementor had to change `tests/test_critic_head_model.py`
   because main's #755 rule changed what `critic-decide` does without pi-subagents (`339104e`).
4. **Most of the 28 hours was a worker that sat.** The hand-back was at 7 Dec 05:56; the implementor's first new commit is 8 Dec 05:44.
   The local logs (`~/.orca/bots/god/loop.log`, `sessions.jsonl`) do not say why the brother-vm worker `ctx_48cce0916fb0` did nothing.
5. **Stacks without a shared file are common.** Of the three stacked PRs with both PRs up (sf#801 on #790, sf#802 on #790, sf#698 on
   #697), two share no file with their base (sf#802, sf#698). sf#802 still needs its base's code: its change runs `libexec/spawn-gate.sh`,
   a file #790 adds. A rule "no shared file, no stack" built from the files an issue names would get sf#802 right only because its issue
   happens to name that path, and would stack sf#698 if "sf-install" in its text were matched to `bin/sf-install`.
   Script: `~/tmp/sf-896/stacks.py` (reads each task's `stack-on` artifact and compares the two PRs' files).
6. **sf#873 (PR #892, open) adds half of this.** Its upkeep brings an open base up to date with main once a stacked PR exists. It does not
   run before the stacked build starts (the upkeep needs the stacked PR), which is the moment #698 needed it.

## Checked model

`docs/models/stack-start/StackStart.tla` (copied from the session): today's config breaks "a stacked PR goes back to its implementor only
for a main change made after its build started" in 5 steps (blocker ready, main moves, build starts on the stale base, PR up, conflict);
the proposed config (the base takes main right before the stacked build starts) holds it. 38 and 32 states, at most 2 main changes.
