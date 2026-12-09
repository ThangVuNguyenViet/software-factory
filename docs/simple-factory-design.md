# A simple factory (design proposal, 8 Dec 2026)

Status: approved by the owner on 8 Dec 2026 ("YES PLEASE", then "please do" to the three decisions below). ADR 0046. Written from the module docstrings, `dispatcher.yaml`, `WORKFLOW.md` and the commit history of 25 Nov to 8 Dec. I have not read every module's callers, so each deletion below needs a caller check first.

## The idea in one line
A task is one row. GitHub holds it. A worker holds a lease on it. The owner is asked twice. Nothing polls to guess what is true.

## The whole flow (this is all the owner should ever see)

    idea -> design session -> [ Gate 1: Approve spec ] -> build -> checks -> [ Gate 2: Merge ] -> done
                                   (grill, prototype and design doc are one sitting)

Six states: `design`, `waiting-spec`, `build`, `checks`, `waiting-merge`, `done`. Plus one side state, `stopped`, with a reason. Today's `dispatcher.yaml` has six steps with a separate grill gate, prototype step and prototype gate. WORKFLOW.md already says approving the spec records all three at once, so the split is leftover.

## Five rules

1. **One store.** The GitHub issue is the task: one `state:<name>` label, approvals as comments. Today GOD keeps its own copies (`items.json`, `needs-you.json`, `filed.json`, `asks`, `bounced`, `leftovers`, `item-links.json`) and `queue.mjs` mirrors them. GOD becomes thin: chat in, issue out, answers from the issue and the wiki.
2. **One function moves a task: `advance(task, event)`.** Events are: worker done, owner answered, CI finished, PR merged. A slow safety tick calls the same function for every open task. It never infers state from five places, so there is no "reconcile" code.
3. **A lease owns everything a worker creates.** Worker, workspace, processes and any page it serves. When the task closes or the lease expires, one `release(task)` removes all of it. A lost worker is a new worker on the same branch (this replaces `resume`). No sweepers, no keepers.
   A lease is lost when its worker shows no progress (no model turn, no commit) for 1 hour after work is handed to it: the worker gets one nudge, and after 3 hours the lease expires and a new worker on the same branch is briefed from the issue (sf#901, proposed; PR #795's hand-back sat about 24 hours because both resume messages hit an Anthropic account refusal and nothing woke the worker again: `docs/research/handback-idle-901.md`).
4. **One page server per machine, serving files by task id.** An owner page is a file plus an answer written as a comment. There is no per-page server to die or re-serve.
5. **One machine, Orca the only spawner.** Add the VM back when a measured need exists (the Mac's 4 GB free disk is a real one; fix that first, with disk, not code).

## What goes

| Group | Modules (lines) | Lines |
|---|---|---|
| Keep (the core) | steps, ledger, workers, merge, prs, askpage, reviewsession, status, route, ui, checks, fmt, gate, classify, launchd, spend, sessions, doctor, dryrun | 4512 |
| Delete: mirrors between two stores | adopt, frontdesk, needsyou, askrelay, queue.mjs, review-gate.mjs | 1929 |
| Delete: sweepers, keepers, restarters | pagekeeper, resume, contain, proc, wtcap, libexec/wt-cap, libexec/contain, focus | 1272 |
| Delete: merge-order machinery | stack, hotfiles | 383 |
| Delete: checks of the checks | redcheck, testrules, plugintest, testevidence, mutation, shouldfix | 687 |
| Delete for now: second and third machine | place, host, reach, machines, sync, sdlcsync, pages | 697 |
| Freeze: learning and reporting | bench, judge, retro, weekly, metrics, outcome, trust, feedback, wiki, libexec/god_wiki | 1979 |
| Freeze: the factory fixing itself | fixes, fold | 355 |
| **Total to remove or freeze** | | **7302** |

The kept core is about 4512 lines. It still includes `workers.py` (824, the only module that calls `orca`) and `ledger.py` (599), both of which should shrink. Tests shrink with the code: today's 23,800 test lines mostly test the groups above.

Merge order: one merge at a time, oldest PR first, the PR updated from main before merging. Use GitHub's merge queue where the plan allows it (to verify). That replaces `stack.py` and `hotfiles.py`.

Verification: the repo's own tests and CI, plus one critic on risky or large PRs (the rule already in `dispatcher.yaml`). The merge page shows the facts. No tests that grade tests.

## The factory fixing itself
A dispatcher bug does not run grill, build, critic and review page. It goes to an ad hoc worker with a plain PR (the 7 Dec rule already allows this). The factory repo takes no new features until the done-when below holds.

## Check it with a model, not with the owner
Model the six states in TLA+ with the `statechart` skill and let TLC find the corner cases: lost worker, answer arriving twice, machine down, merge during rework. Each action names the function it stands for.

## How to get there (strangler, not rewrite in place)
1. Freeze: no new features or ADRs in software-factory. Stop the learning and reporting jobs.
2. Build `advance` and `release` beside the current tick, behind a flag, on a throwaway repo.
3. Run 10 tasks end to end on a throwaway repo, including a failure, a Send back and a cold resume.
4. Move one real repo (not software-factory) over. Compare token spend with `loop pi-cost`.
5. Delete a group from the table only when nothing calls it. One PR per group.

## Done when
- 10 tasks in a row reach merge with no manual fix and no fix ticket.
- No module exists whose job is to clean up after another module.
- The core is under 3,500 lines of Python (today's kept list is about 4,500; 3,500 is a target I picked, to be revised once the callers are checked), and the flow fits on this page.
- Token spend per merged task is measured and shown to the owner.

## Decisions (owner, 8 Dec 2026: "please do")
1. Start on one machine: yes.
2. GOD becomes stateless (chat in, issue out, answers from the issue and the wiki): yes.
3. Freeze retro, judge, bench, weekly metrics and the self-fix loop until Done-when holds: yes.

## Constraints
- A worker handed work that shows no progress (no model turn, no commit) gets one nudge after 1 hour (sf#901, proposed).
- Its lease expires after 3 hours with no progress, and a new worker starts on the same branch, briefed from the issue (sf#901, proposed).

## GOD stays on Haiku (owner, 8 Dec 2026: "GOD needs to be Haiku")
GOD's job is made small enough for Haiku, instead of moving GOD to a bigger model:
- One command per kind of request: `work "<owner words>"` starts an Opus worker at once (ad hoc, no grill, no owner gate) for anything that is not a product feature; `idea "<owner words>"` files a product task; `status` prints the truth for every task (live or dead page, worker alive, machine) in one table.
- GOD never says "I can't": every request maps to one of those commands. GOD never turns a fix, a check or a "verify" into a design session.
- The judgement (diagnosis, design, root cause) is always the Opus worker's, never GOD's.
- Built 8 Dec 2026: `~/.orca/bots/god/bin/god` (work, idea, status) and a 366-word SOUL.md (was 1,544; backup SOUL.md.pre-haiku3-20261208). The core (step 3) keeps `god` as GOD's only seam: when `dispatch` commands change, `god` changes with them and SOUL.md does not.

## Principles above every other rule (owner, 8 Dec 2026)
"1. primary paths should be easy flowy 2. any adhoc paths should be possible. I don't want a NO from the orchestrator, anywhere at all. I also don't want a quick shortcut fix, rather than looking at the problem as a whole and actually FIND THE ROOT CAUSE AND FIX. THE SPIRAL 1000+ commits is UNACCEPTABLE"

1. **The primary path flows.** idea -> design session -> Approve spec -> build -> Merge, with nothing else asked of the owner and nothing for him to restart, re-serve or chase.
2. **Any ad hoc path is possible.** GOD, the dispatcher, a page, a script or a check never answers the owner with a refusal. Every request ends with a worker doing it (`god work`). Code may refuse a *bad state* (for example, a merge without his decision) only by turning it into a question to him or into work for a worker, never into a dead end.
3. **The invariant tests limit the factory's own code, never a request.** One store, no cleaners and the line budget fail a PR that adds code; they never stop a worker from doing what the owner asked.
4. **Root cause, not shortcuts.** Every fix names its root cause, and the earlier fixes of the same kind, in the PR body. A failure of a kind seen before is fixed by changing the design that allows it, not by one more guard. If the honest fix is bigger than the ticket, the worker says so and does the bigger fix (or asks once), instead of patching.
5. **The spiral is measured.** The weekly line in the owner's report: commits, fix commits, and net lines in the factory. The target is fewer each week until Done-when holds.

## Amended 8 Dec 2026: other machines stay (owner: "nope, I want other machines to work with us as well. But I thought those VM things are Orca features, those are first class features, no?")
Rule 5 "one machine" is withdrawn. Other machines stay, used only the way Orca supports them (paired Orca servers, `worker-start --on <environment>`), with nothing of ours around it:
- Orca starts and reaches the worker on the other machine; the dispatcher only picks which machine. No ssh reach checks, no ssh page tunnels, no rsync of review pages.
- A worker on any machine gets everything from the issue and git; no brief points at a file on the Mac (cause of VM workers asking GOD to paste Mac files, 8 Dec).
- Owner pages are served on the Mac only, built from what is pushed (the PR, the issue), never from a folder on another machine.
- Only the dispatcher loop in its own Orca terminal calls Orca (decision 2 of the 8 Dec round, proposed), so no cross-machine Run binding from page servers or scripts.
- Skills and rules reach other machines the way code does (git pull by sf-install), not by a per-tick rsync.

## Round 1 decisions (owner, 8 Dec 2026: "agree"), and the rule of thumb "Embrace Orca, not fighting it"
1. The old flow stops building factory work now: the queued software-factory tasks are held and the open software-factory PRs are closed, except #908 (every Send reaches someone) and the freeze PR.
2. Only the dispatcher loop, in its own Orca terminal, calls Orca; page servers and scripts write an event that the loop acts on.
3. Orca's own Needs-you items are the waiting list; our mirror of it is deleted.
4. Our Chrome pages stay for the owner's decisions (grill, review, one question).
5. A worktree is removed by release(task): after its PR merges or its task closes, never while work is unpushed.
6. Accepted losses: stacked PRs, the red-test proof, post-merge outcome checks, earned autonomy (other machines stay, see the amendment above).
7. Unfrozen: the GOD replay test only.
Rule of thumb above all design choices: embrace Orca, not fight it. Where Orca has a feature, we use it as shipped; where it refuses something, we change our design, not wrap Orca. A "two towers" review decides the final setup before the core is built (docs/research/orca-two-towers-261208/).

Amended 8 Dec 2026, decision 6 (owner: "`stacked PRs` `skipping review for trusted kinds of change` I still want this."): stacked PRs and earned autonomy (skip the review page for a kind of change that has earned trust) stay. The accepted losses are only the red-test proof and the post-merge outcome checks. Both kept features are rebuilt on the core's one store, not carried over as they are; the two-towers review decides how.

## Rounds 2 and 3 (owner, 8 Dec 2026: "agree all"), from the two towers and their live tests (docs/research/orca-two-towers-261208/)
Round 2:
1. Design and build are two workers: the design worker on the Mac, a fresh build worker on any ready machine.
2. Earned trust: after 5 clean merges of one kind (tests, ui, backend, config; merged with no Send back) the owner gets one question "Let these merge without the review page?"; his yes is a committed line; one later Send back of that kind takes it away. Docs keep merging on their own.
3. The builder decides when a PR gets an independent reviewer, from the risky-path list in its brief; no script.
4. No quick-reply buttons on Orca items: decisions stay on the Chrome pages.
Round 3:
1. A new Orca bot, Factory, coordinates every workflow worker and owns their items. Exactly one Factory chat coordinates; it runs code (advance), not model turns; nothing ever calls run-use. Every worker is linked to its item (--item, or item link for --on workers, and again after each reopen). GOD stays the owner's chat and hands work to Factory.
2. Our own merge step (~120 lines): the owner's Merge decision names the PR head; the step checks that head and green CI (gh pr checks --watch, run once after Merge), then gh pr merge --match-head-commit. Orca's pr_merged / ci_failed events are used where the Orca GitHub app is installed (Braise-Lab); not relied on.
3. Review pages are built and served on the Mac; a build on another machine names its page's path in worker_done and the Mac copies it.
4. brother-vm is fixed: a working model login, paired over Tailscale (no ssh tunnel), Orca cleanup rules on. my-pc has all 8 repos set up in Orca (8 Dec); its briefs call orca-ide.
Placement checks that a machine can run a model, not only that it answers.

## CI is not a blocker (owner, 9 Dec 2026: "WE already decided that CI isn't a blocker, if it's stop working we do those in our Mac or VM")
Corrects round 3 decision 2. The merge step and any deploy never wait on GitHub CI alone. When CI is green at the head, use it. When CI is stuck, queued, cancelled or the runner is down, the same checks run on the Mac or a VM against that exact head (the repo's own test, typecheck and lint commands), and their result, with the command and its output, is recorded on the PR as the check. A red result on our machine is a real failure; "CI did not run" never is. Deploy follows the same rule.

## The core against OpenAI Symphony's SPEC (owner, 8 Dec 2026: "YES")
The core is built against Symphony's published service spec (https://github.com/openai/symphony/blob/main/SPEC.md, Draft v1, read in full on 8 Dec 2026). What we take as is, and each departure with its reason:

| SPEC section | Symphony | Our core | Why |
|---|---|---|---|
| 1, 2 Problem, goals | A daemon reads a tracker, gives each issue a workspace and runs an agent in it; restart recovers from the tracker and the filesystem, with no database | Taken as is: the tick reads GitHub issues, each task gets an Orca worktree and a worker; restart is briefed from the issue and git | The goal and the no-database recovery are exactly ADR 0046's one store |
| 2.2 Non-goals | No rich UI, no general workflow engine | Departure: two owner pages (Approve spec, Merge) | The owner decides twice; a page with buttons is how he does it (AGENTS.md). Nothing else is UI |
| 3.1 Components | Workflow loader, config, tracker adapter, orchestrator, workspace manager, agent runner, status, logging | Taken: `dispatcher.yaml` + `steps.py` (config), `ledger.py` (tracker adapter), `advance`/`release` (orchestrator), Orca (workspace manager and agent runner), `dispatch status` (status), the loop log | One module per component; nothing else gets a module |
| 3.3, 10 Agent runner | Codex app-server over stdio, launched by Symphony | Departure: Orca is the only spawner. Factory's one coordinating chat starts every worker (`worker-start --item <n>` on the Mac; `--on <machine>` plus `bot item link` elsewhere, again after a reopen) and never calls `run-use`; Pi and Opus are the agent | Orca owns terminals, runs, mail and paired machines; a second chat or `run-use` silently splits a task's Run (live test 1); "embrace Orca, not fight it" |
| 4.1.1 Issue | Normalized issue with `id`, `identifier`, `state`, `labels`, `blocked_by`, `dispatchable` | Taken: a task is a GitHub issue; `state` is its one `state:<name>` label; `blocked_by` from "Blocked by #n" | GitHub issues are the tracker (ADR 0046 one store) |
| 4.1.4, 9 Workspace | Deterministic per-issue directory under one root, reused across runs, hooks, path invariants | Departure: an Orca worktree per task on the task's branch, created by Orca; `release(task)` removes it (`orca worktree rm`, with `--environment <machine>` on another machine) once the PR merges or the task closes, never while work is unpushed | Orca creates worktrees; brother-vm's cleanup rules stay off because they cannot see Mac items, so the core's release does it |
| 4.1.5-4.1.8 Run attempt, session, retry entry, runtime state | One in-memory authority; retry entries with backoff; nothing persisted | Departure: no in-memory state at all; the lease (worker, its dispatch id) is a comment on the issue, so a cold restart of the tick loses nothing | The tick restarts often (launchd, cut-overs); one store means even the claim lives on the issue |
| 5, 6 WORKFLOW.md, dynamic reload | Prompt and config in a repo-owned `WORKFLOW.md`, reloaded on change | Partly: `dispatcher.yaml` (steps, roles, machines, hold) is read on every tick, so a change applies at the next tick; prompts live in the skills | Read-per-tick gives reload with no watcher; skills are already where the flow lives |
| 7.1 Claim states | Unclaimed, Claimed, Running, RetryQueued, Released | Taken in spirit: a lease is held (worker running) or released; `release(task)` ends everything the worker made | Same model, stored on the issue instead of in memory |
| 7.1 Issue states | The tracker's own states; the service does not define them | Departure: six states of our own (`design`, `waiting-spec`, `build`, `checks`, `waiting-merge`, `done`) plus `stopped` | The owner's two gates are states the tracker has no word for |
| 7.3, 8.1 Poll tick | Reconcile, validate, fetch, sort, dispatch | Taken: the tick calls `advance(task, event)` for each open task; events (worker done, owner answered, CI finished, PR merged, lease expired) call the same function at once | One function moves a task; the tick is only the slow safety net |
| 8.2 Candidate selection, sort | Active state, `dispatchable`, required labels, not claimed, slots; priority then age | Taken: open, not `hold:` repo, not blocked, no live lease; oldest first | `hold:` is our `required_labels` in reverse (ADR 0046) |
| 8.3 Concurrency | Global and per-state slots | Departure: no count; the machine's spawn gate (RAM, CPU, disk) decides | Owner, 6 Dec 2026: only the spawn gate limits a machine |
| 8.4 Retry and backoff | Continuation retry after 1 s; failures back off 10 s x 2^n up to 5 min | Departure: a lost or failed worker becomes one new worker on the same branch after the lease expires (no progress for 3 h, one nudge at 1 h); no backoff queue | Our runs are hours long and cost tokens; a fast retry loop is what burned tokens before |
| 8.5 Reconciliation | Stall detection; stop runs whose issue went terminal | Taken: lease expiry is the stall rule; a closed issue calls `release(task)` | Same rule, one code path |
| 8.6 Startup cleanup | Remove workspaces of terminal issues at start | Taken, as `release(task)` for each closed task the first tick sees | No separate sweeper: the same function as a normal close |
| 10.5 Approvals, user input | Implementation-defined; a run must never stall on input | Taken: a worker never waits on a prompt; a question for the owner becomes a one-question page, anything else is the worker's call | Same rule ("no NO, no dead end", owner principle 2) |
| 11 Tracker adapter | Two reads (by state, by id); writes are the agent's tools | Partly: two reads; the core also writes one `state:` label and approval comments | The owner's gates are written by the core, not by an agent |
| 12 Prompt | Strict template with `issue` and `attempt` | Taken: the brief is built from the issue and the attempt (a new worker on the same branch is told it is a restart) | Same contract |
| 13 Observability | Structured logs; optional status surface and HTTP API | Taken: one JSON line per action; `dispatch status` and GOD's `status` show the truth per task (page live or dead, worker alive, machine) | Same, no dashboard of our own |
| 13.7 HTTP server | Optional dashboard and JSON API | Departure: one launchd page server on the Mac serving grill, ask and review pages by task id; a click is an issue comment plus `send --from bot:Factory --item <n>`; review pages are built on the Mac by `bin/ship review-page` from the pushed PR at its head, with the implementor's screenshots (UI work runs on the Mac) | The pages are the owner's decisions, not a dashboard; files from another machine never reach the Mac (live test 4), so nothing is copied between machines |
| 7.3 Merge (ours; Symphony leaves it to the agent) | The agent's tools write the tracker and the PR | Departure: our merge step (about 120 lines). The owner's Merge names the head; green CI at that head is used when it ran; when CI is stuck, queued, cancelled or down, the repo's own checks run on the Mac or a VM at that exact head and the command and output go on the PR as the check; then `gh pr merge --match-head-commit`. Stacked PRs use `--base-branch`, and a base merging sends the child a rebase message | GitHub Free has no required checks or auto-merge (live test 7), and CI is never a blocker (owner, 9 Dec 2026) |
| 14 Failure model | Retry worker failures; skip a tick on tracker failure | Taken: a tracker failure skips the tick; a worker failure goes back to its own session, then lease expiry; nothing files a fix issue | Fix filing is how the factory spiralled (ADR 0046 freeze) |
| 15 Security | Implementation states its trust posture | Taken: trusted Mac, workers run with the owner's credentials; a merge needs the owner's decision on record | The owner's rule, unchanged |
| 17, 18 Tests, definition of done | Conformance matrix | Taken in kind: the TLA+ model of the six states (TLC), the three CI invariants below, and 10 throwaway tasks in a row to merge | Model plus invariants instead of a test per module |
| Appendix A SSH workers | Remote hosts over SSH as a pool | Departure: other machines are Orca paired servers only (`worker-start --on`); no ssh, tunnels or rsync of ours | Owner amendment of 8 Dec 2026: other machines stay, through Orca |

## The three invariants (CI, `tests/test_invariants.py`)
Each fails a PR that adds factory code against the rule; none ever stops a worker doing what the owner asked (principle 3). Each allow-list may only shrink: an entry that no longer offends also fails the test until it is removed.
1. **One store**: no module writes task state outside GitHub. The test lists every module in `bin/dispatch`, `dispatcher/`, `libexec/` and `god/` that writes a file, and every state-file name GOD's home keeps (`items.json`, `needs-you.json`, `filed.json`, `asks`, `bounced`, `leftovers`, `item-links.json`).
2. **No cleaners**: no module whose job is to clean up, re-serve or reconcile after another (sweep, keeper, reap, orphan, wt-cap, resume, tidy, prune, reconcile in a module or function name).
3. **Line budget**: `dispatcher/*.py` plus `bin/dispatch` stay at or under the budget in the test; it starts at today's count (14,384 lines on main, 9 Dec 2026, budget 14,400; the first delete PR, the frozen modules, took it to 13,414 and the budget to 13,450; it was 13,388 on 8 Dec, and #792's sweep and the item thread came in since) and each delete PR lowers it (the test fails once the code is 500 lines under the budget). Target: 3,500 (Done when).

With empty allow-lists all three fail on main today: 58 modules write files of their own, 9 name GOD's state files, 16 are cleaners or define cleaner functions, and the core is 14,384 lines.
