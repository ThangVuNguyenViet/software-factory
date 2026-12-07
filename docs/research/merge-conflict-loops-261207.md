# How merge queues stop an approved PR bouncing on conflicts (7 Dec 2026, sf#736)

Question: when several approved PRs touch the same files and merge one after another, how do mature merge systems keep one PR from
being sent back for a conflict again and again, and what do they do by script versus by a person or agent?
Written by the #736 design session from the sources below (the Sonnet researcher was not reachable from this harness).

## What happened on PR #669 (the evidence)

- Owner approved the Merge at 19:52 UTC on 6 Dec together with a batch; #670, #725, #719 and others merged in the next hour, all
  touching `bin/dispatch` and `dispatcher/*.py`.
- 20:05 merge failed (conflict) -> build worker resolved, critic, verify -> 20:48:07 verified.
- 20:48:18 merge failed again: #725 and #719 had merged at 20:45-20:46, between the fix and the merge.
- 20:48:38 the warm worker merged main again in 20 seconds; then another full critic round; merged 21:08.
- Each conflict fix got a full fresh critic (the implementor judged "big"). Both critics found a real Must-Fix in the resolution
  (main's new resume guard did not know #669's spend cap; an agent's merge counted as the owner's). Implementor spend $5 -> $16.
- The window between "fix pushed" and "merge tried" was 20 to 40 minutes, mostly the critic; main moved several times in it.

## Sources and what each does

1. GitHub merge queue (https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/configuring-pull-request-merges/managing-a-merge-queue).
   Approved PRs enter a queue; each is tested on top of main plus the PRs ahead of it, and merges only from the queue, so main never
   moves under the PR being merged. A PR that fails or conflicts is removed and its author re-queues it. No cap, no escalation.
2. The "not rocket science rule" and bors (https://graydon2.dreamwidth.org/1597.html, https://bors.tech/documentation/).
   Main only ever moves to a commit that was tested as main + this change. One merge at a time (or a batch), serialized.
3. Mergify merge queue priorities (https://docs.mergify.com/merge-queue/priority/). Priority rules let a PR jump ahead in the queue;
   a high-priority PR can interrupt the running batch. This is the "bounced PR goes first" pattern.
4. Uber SubmitQueue, "Keeping master green at scale", EuroSys 2019 (https://www.uber.com/blog/research/keeping-master-green-at-scale/).
   Builds a conflict graph from the files/targets changes touch; changes with no overlap merge in parallel, overlapping ones are
   ordered. Overlap of touched files is the cheap, script-only predictor of a conflict.
5. Zuul speculative gating (https://zuul-ci.org/docs/zuul/latest/gating.html). Tests each change on top of the changes ahead of it in
   the queue; a failure ejects only that change and re-tests the ones behind it.
6. GitHub "Update a pull request branch" REST call (https://docs.github.com/en/rest/pulls/pulls#update-a-pull-request-branch),
   `gh pr update-branch`. Merges the base into the head server-side, no checkout, no model; fails with 422 on a real conflict.
7. Graphite stacks (https://graphite.dev/docs/restack-branches). When a lower PR merges, the CLI restacks the ones above by script;
   only a real conflict stops and asks the author.

## Patterns, and how they fit the factory

- **Serialize overlapping merges** (1, 2, 4, 5): main never moves under the PR being merged. The factory merges one task per tick
  but does not order overlapping ones, and a conflict fix takes 20-40 minutes, so other approved PRs on the same files land in that
  window. Ordering only PRs whose files overlap (4) keeps unrelated work merging in parallel.
- **Priority for the bounced one** (3): the cheapest form of ordering: once a PR came back for a conflict, overlapping approved PRs
  wait until it has merged.
- **Script merges of the base** (6, 7): clean updates need no person and no model. They do not prevent a textual conflict, but run
  early (while the PR waits for the owner, or when a stack's base merges) they surface the conflict before the Merge click, and a
  stacked PR whose base merged needs no worker when the merge is clean.
- **No cap, but no loop either**: none of the queues caps hand-backs or escalates to a person; they make the loop impossible by
  ordering. The owner's 6 Dec rule ("no cap on conflict hand-backs", conflicts are never his) matches that.
- **Checking a resolution**: the queues only re-run tests. Here the two critics on #669's resolutions each found a real semantic
  merge bug, so tests alone would have merged both bugs; one scoped look at the resolution earns its cost, three full rounds do not.
