# Owner requests audit, 9 Dec 2026

The owner asked: "a LOT of the stuff I've given out are forgotten, either not making into issue, or these issue are not picked up ... audit, retro all the requests coming from me". He raised it after the "$1 thing in carehub" (the 1 USD first month, which turned out to be designed and never built).

## What was read

- GOD's Pi transcripts since 27 Nov (`~/.pi/agent/sessions/--Users-vietthangvunguyen-.orca-bots-god--/`): 2,512 user turns. With Orca's injected blocks and agent mail removed, 709 are the owner's own words. For 406 of them GOD made no tool call (most are questions and answers; the rest are listed below).
- `routes.jsonl`: 155 routing decisions. 38 were `adhoc` (`god work`, from 8 Dec), and nothing ever read them back.
- Orca items: 313 in total. 137 are open with no running worker and no open PR (87 In progress, 44 Waiting, 6 Planned). For example, item 160 (the 1 USD research) still says "Waits for the queue-fix handoff from Retro", and that queue was retired days ago.
- `god status`: 124 open dispatcher tasks. 54 of them "wait on the build or prototype worker to finish".
- Every worktree on the Mac, brother-vm and my-pc, checked for commits that are on no remote and for uncommitted changes.

## Causes, each fixed in code (this PR) or listed for a decision

1. **Picked-up issues stall forever behind a dead worker.** Of the 54 tasks "waiting on the worker to finish", only 5 (all on my-pc, today) have a live session. The rest break down as follows:
   - 15 Mac sessions read `ready / exited`.
   - 3 brother-vm sessions read `ready / exited`.
   - 24 brother-vm sessions are `unverifiable`.
   - 6 sessions read `succeeded` but were never recorded.

   Two things let this happen. First, Orca sends its "stopped without reporting" notice once, and a "Waiting: <tests>" note silences it (`askrelay.stop_verdict` returns quiet). Second, `resume.lost` counted only `stopped` or `gone` sessions. So when a worker's process exited, its background job died with it, and the task was never looked at again. One example is carehub#1158, which has said "Waiting: CareHub inbox and web suites" since 8 Dec 07:03. 830 of the recent loop lines are "build worker already told about build".

   Fix: `resume.idle` together with `nudge_idle`. A session idle with its process exited and no `worker_done` (its last note older than 45 min) is told so once every 6 h, which wakes it with its context. After 2 nudges, one fresh worker starts from the pushed branch, pointed at the old worktree.

2. **Ad hoc requests are tracked nowhere.** `god work` (ADR 0046) told its worker "no issue" and wrote one line in `routes.jsonl`. When a worker died (model not found, rate limit, an exited session), the request disappeared. The owner's 6 Dec request "make GOD bot more issue eager" went the other way two days later.

   Fix: `dispatch request` (now what `god work` runs) files an `owner-request` issue first, then starts the worker, then writes its dispatch id on the issue. The worker closes the issue with its report. Each tick (`dispatcher/requests.py`) does the following for every open request:
   - restarts a lost worker, at most 2 times;
   - tells a worker that reported but left the issue open to close it or say what is left;
   - lists all of them in `god status`.

3. **Approved designs close without a build ticket.** A docs-only PR merges, ADR 0018 finishes the task, and nothing builds the design. Four were found:

   | Issue | Design | Build ticket filed today |
   | --- | --- | --- |
   | carehub#1133 | 1 USD month, PR #1145 | none: the owner dropped it |
   | carehub#1261 | inbox conversation in Vietnamese, PR #1347 | carehub#1365 |
   | paino#197 | split chords, PR #203 | paino#216 |
   | braise-ai#6 | call-to-action, PR #21 | braise-ai#22 |

   Fix: `dispatcher/designbuild.py`. When a docs-only merge adds a design doc and no ticket names the issue as its parent, one `step:build` ticket is filed, approved like its parent.

4. **software-factory is held** (`dispatcher.yaml` `hold`, ADR 0046, owner 8 Dec). 36 sf tasks are frozen, including the owner's own asks:
   - #665: disk cleanup ticker
   - #691: page servers outlive the worker ("This site can't be reached")
   - #787: CI fallback
   - #682 and #708: GOD acts instead of "I can't"
   - #767: brother-vm stays reachable

   The hold was the owner's decision, so this PR leaves it. Owner requests are exempt: the request pass runs in held repos too.

5. **Work never pushed.** Eight stale worktrees held commits that were on no remote, or uncommitted changes. All were pushed as `wip/<branch>` on 9 Dec:
   - paino-179-build: 17 commits
   - paino-206-build: 2 commits plus 16 changed files
   - carehub-1158-grill: 3
   - remarketing-research: 2
   - carehub-1162-prototype: 1
   - sf coral: 1
   - sf corbina: 1
   - sf-809-grill: 1

   brother-vm and my-pc had none that were stale.

## Requests seen in chat with no issue or worker (sample, checked by hand)

- 6 Dec, "every grill session come with an optional /skill:be-ambitious ... okay do that": filed as sf#689, which was closed while still at `step:grill`. Neither the batch-grill-me nor the grill-with-ui skill names be-ambitious.
- 6 Dec, "disk clean up ... a ticker": filed as sf#665, held.
- 7 Dec, "LLM transcripts are gold ... cold cheap vault": no issue found.
- 30 Nov, "push all wip work in github as wip so we can safely prune": not done until this audit (item 5 above).
- 28 Nov, "the explanation & the 5 minute pitch request I've asked you for earlier": already a repeat at the time. Nestlé work was later paused by the owner.

## The 137 open Orca items with no worker and no PR (second pass, 9 Dec)

Every item was matched to its GitHub issue by title; the list is `2026-12-09-orca-items-triage.md`. 106 are done or dropped and only the item was left open; 31 point at an open issue the dispatcher runs. Workers cannot write bot items, so GOD closes them.

What the pass found that nothing was carrying:
- **Labels removed in bulk.** On 5 Dec at 06:55 a relabel took `step:grill` off paino#160 and baron#219 with nothing after it; the dispatcher reads only labelled issues, so both dropped out. Across all repos' label history, only these two (plus recsys#19, deferred by the owner, and sf#615, held) lost a step label while open.
  - baron#219: the research (`~/tmp/item-164/report.md`, 3 Dec) was never committed. Committed and merged as baron PR #237 (docs only); #219 closed.
  - paino#160: `feat/find-a-song-109` is 11 commits ahead of main (PRs #108, #125; 101 files) and never reached main. `step:grill` restored, no approval added.
- **A finding that waited on a fix and was never routed.** Item 326: CareHub onboarding screens show made-up results ("23 pages read · 847 products", "Bot on since 12-11") and the handbook upload is a 1.4 s timer that saves nothing; all still on carehub main. Filed as carehub#1371.
- **Not a leak:** seven `approved:grill` issues at `step:grill` (carehub#1243, #1238, #1308, #1216, #1054, baron#233, paino#146) are trackers whose children run; `dispatch status` mislabels them "moves it to build".

Recommendations: closing GOD's items for issues the dispatcher has closed: won't do here (items are GOD's; the owner-request issue now carries `god work`); the status line for trackers: won't do here (cosmetic, one line in dispatcher/status.py).
