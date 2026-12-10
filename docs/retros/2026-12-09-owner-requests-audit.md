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

## Third pass (9 Dec, 16:00 to 17:00)

**#978 works.** The loop restarted at 0731f92 or later and sf#969's lost worker got a successor in the dispatcher Run: ctx_dac084ef4b4f, created 09:02:45Z, `live`, run_9846c507a3d5. The issue comment came at 09:02:54Z. sf#970 and carehub#1386 were restarted on my-pc in the same minute. No `consumer_fenced` on a worker-start appears in loop.log after line 40956.

**A defect it uncovered, fixed in this PR.** loop.log has no `request-restart` row for any of those restarts. At line 41054 the next tick failed in a different place: the tell to sf#970's my-pc worker was `send --environment my-pc` with no Run, and Orca refused it as `consumer_fenced`. The exception left `check_all`, so:
- the rows already made in that pass were never printed;
- every request after sf#970 went unchecked on every tick;
- sf#970 was never marked told, so the next tick failed the same way.

Two changes fix it. `check_all` now gives each request its own row, and an error becomes a `request-error` row. The tell now goes through `workers._send`, which binds the worker's own Run and uses `--on` for another machine, as every other worker message already does.

**Requests since the first pass (GOD's transcript, 04:00Z on).** Every request the owner made was routed with `god work` or answered in chat:
- Linear: answered. Tagging GOD is the trigger; that has not been tested yet.
- The release worker: it was alive, and GOD told it to wait for its jobs.
- "Agent's pane is no longer available": the owner said he would close those himself.
- Answers on pages: relayed to 9 workers.

Requests routed before #959 (until 07:32Z) have Orca items but no issue. This is what those items carry now.

**GOD's 100 open items (16:20).**

| What carries the item | Count |
| --- | --- |
| An open PR | 28 |
| An open issue the dispatcher runs | 13 |
| A worker reporting `working` | 10 |
| An open issue found by hand (sf#893, baron#233, carehub#1179, #1289, #1290, #1291, #1343 to #1346, #1371, #1381 to #1384) | 11 |
| Nothing: the last worker completed, or the work is done elsewhere | 38 |

The 38 for GOD to close are: 218, 222, 232, 283, 296, 297, 304, 311, 312, 315, 316, 317, 319, 321, 322, 324, 328, 330, 331, 352, 368, 370, 372, 380, 383, 384, 386, 387, 388, 391, 393, 395, 398, 407, 408, 409, 414 and 419. Workers cannot write items. Of the second pass's still_open list, 18 are still open, and all 18 are in these 38.

**Issues filed but not picked up.** None were found outside software-factory's hold. The hold covers sf#893 ("a PR left 2 days is rebased or closed", carehub#1290 T7), which sits at `step:build` and is frozen by the owner's hold (ADR 0046).

**WIP with no PR.** There are 105 `wip/*` branches on GitHub with no PR. Most are prune backups from 30 Nov and 3 Dec. Draft PRs were opened for every one saved since 5 Dec that is tied to a task, and for four Mac worktrees idle for over 3 hours whose work was on no remote:

| Repo | Draft PRs | From idle Mac worktrees |
| --- | --- | --- |
| software-factory | #981 to #985 | nautilus, sf#895 follow-up, in #985 |
| carehub | #1399 to #1403 | carehub-1146-build, 123 files on PR #1379's branch, in #1403 |
| paino | #224 to #227 | paino-165-build, 98 files on PR #170's branch, in #226; paino-175-build, 4 commits, in #227 |

One more save was pushed as a branch only, with no PR: my-pc's carehub-1371-grill has uncommitted prototype files while its grill worker waits on the owner, so they went to `wip/carehub-1371-grill`. brother-vm holds no unpushed work.

Pushes only: carehub-1301-build (changed one minute before the check) and my-pc's 1376 and 1389 builds have live workers, so they were left alone.
