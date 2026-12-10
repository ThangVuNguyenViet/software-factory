# Software factory

How the owner's work moves from an idea to a merged PR across projects and machines. The research behind these terms is in docs/research/god-orchestrator-sota-261204.md.

## Work

**Task**:
One unit of work the owner asked for. It goes through the owner gates on its way to a merged PR, and its record lives in the task ledger.
_Avoid_: item, job, ticket (when meaning the whole unit)

**Task ledger**:
The single record of every task and the step it is at. It is the source of truth; Orca items only show it.
_Avoid_: queue, worker-queue, items list

**Step**:
Where a task is in the pipeline: grill, prototype (UI only), build, verify, review page, merge.
_Avoid_: phase, status, stage

**Separate**:
The owner's label on an issue: it runs as its own task, never routed into a design session and never folded into another task (owner, 6 Dec 2026, sf#686).
_Avoid_: standalone, opt-out flag

**Fold**:
Closing a new issue into an open task in the same repo because it is the same code change (the same files, module or PR), never because it shares a topic (owner, 6 Dec 2026: "a fold needs the same code change, not the same topic").
_Avoid_: merge, dedupe

**Route**:
Sending a new idea to an open design session as a new round, closing its issue (ADR 0026).
_Avoid_: fold, assign

**Planned child**:
An issue a design session split off on purpose: it names its parent ("parent #n") or an open issue lists it on a list line ("- #n ..."). It is its own task, never routed or folded (ADR 0019, ADR 0030).
_Avoid_: sub-task, related idea

## Owner gates

**Owner gate**:
A step that a task cannot pass until the owner's approval is recorded. There are three: the grill, the prototype preview (UI work only) and the review page before merge.
_Avoid_: checkpoint, point, gate (alone), review gate

**Capacity check**:
The reading of a machine's free memory, CPU and disk that decides whether a worker can start there now.
_Avoid_: spawn gate, gate, HOLD rule

**Open design session**:
A design session that still runs: its idea is being grilled, or its tickets are filed and not all merged or closed. A related idea goes there as a new round instead of starting another (owner, 6 Dec 2026: "resume a warm, related session before starting a new one"; ADR 0026). `dispatch sessions --open` lists them.
_Avoid_: grill (for the session), open task

**Stack**:
Two or more PRs where each sits on the branch of the one below it, because its ticket is blocked by that one. The owner merges them bottom-up; when one merges, the PR above is retargeted to main (owner, 6 Dec 2026; ADR 0028).
_Avoid_: chain, train (the train is the old merge queue)

A PR in a stack takes main only through its base: the dispatcher brings the base up to date with main first, then the PR above merges its base; it never merges main itself while its base is open (owner, 8 Dec 2026, sf#873; ADR 0044).

**Fresh base**:
A blocker's branch that has every change main had at the moment a stacked build starts. The dispatcher has GitHub merge main into it first, and the stacked build starts only on a fresh base (owner, 8 Dec 2026, sf#896 Q1 A; ADR 0045).
_Avoid_: rebased base, updated stack

**Own change**:
What a task's PR changes by itself: the diff of its commits that are on neither main nor its base. A task is done when its own change is on main, never when its PR merged into another branch (owner, 8 Dec 2026, sf#873).
_Avoid_: real diff, net change

**Scope bleed**:
A PR whose diff against its base shows files outside its own change, because its base is behind main or another task's branch was merged in (PR #688: 4,513 / 4,593 lines for a small change). `worker-done` refuses it; the merge check and `critic-decide` warn (owner, 8 Dec 2026, sf#873).
_Avoid_: diff noise, drift

**Blocked-by edge**:
A dependency between two tickets that the dispatcher reads: GitHub's own blocked-by link, or the issue's "Blocked by" section (ADR 0028). The only form of dependency that holds a build.
_Avoid_: dependency note, soft dependency

**Prose dependency**:
A sentence in an issue's body or a person's or session's comment that names another ticket to wait for ("Builds on #15", "start after #15's PR merges", "depends on #15") with no blocked-by edge behind it. The dispatcher turns it into a blocked-by link before any build starts; quoted text, its own comments and retro or fix issues never count (owner, 6 Dec 2026; ADR 0030).
_Avoid_: hint, implied dependency

**Ready** (of a PR):
Pushed, reviewed (approved, or the last review round reached) and with its review page built, so the task is at the merge gate. A ticket blocked by it starts then, without waiting for the owner's Merge (ADR 0028).
_Avoid_: done, merged

**Warm session**:
A session whose worker is live and was active within the warm window (`resume.warm_minutes`, 60 by default): resuming it keeps its context cheap. A cold one is resumed from its ledger and transcript (owner, 6 Dec 2026; ADR 0014, 0026).
_Avoid_: hot, active (alone)

**Finished worktree**:
A worktree whose task is over: its PR merged, or its issue is closed and every ticket it filed is closed, and no agent has worked in it for an hour. The cleanup ticker removes it after saving its leftovers (owner, 6 Dec 2026, #665; ADR 0038; the closed-task rule is ADR 0030, sf#701).
_Avoid_: stale worktree, dead worktree

**Orphan worktree**:
A folder git lists as a worktree that Orca does not list, so no Orca agent can be in it (Pane-era reserves, hand-made checkouts). Removed after 7 days untouched, its leftovers saved first (owner, 6 Dec 2026, #665).
_Avoid_: zombie, leftover

**Leftovers**:
What a worktree holds that is not on GitHub when it is removed: uncommitted files, saved as a patch, and unpushed commits, saved as a git bundle, under `~/.orca/bots/god/leftovers`.
_Avoid_: backup

**Unique bytes**:
The disk a worktree adds beyond what it shares with the pnpm store and git's objects: its files with a single link.
_Avoid_: worktree size

## Roles

**Dispatcher**:
The non-LLM service that moves tasks through steps, places workers on machines, retries, and refuses to pass an owner gate without approval.
_Avoid_: router, queue, drain loop, GOD (for this part)

**Front desk**:
GOD's chat. It talks to the owner, puts owner-gate questions to them, and makes judgement calls; it does not schedule.
_Avoid_: router, orchestrator, GOD (for the whole system)

**Waiting page**:
A page in the owner's Chrome that waits on his answer (a grill page, a review page, a one-question page), served on localhost by some process. A **dead page** is one whose address no longer answers because that process stopped (owner, 7 Dec 2026, #682).
_Avoid_: site, server (for the page)

**Hand off**:
What the front desk does with the part of a goal it cannot do itself: give it, with the facts it read, to the part of the system that can (the dispatcher, a live worker, a new step:grill issue), and say so, instead of telling the owner "I can't" (#682).
_Avoid_: escalate, give up

**Slice**:
One behaviour change backed by one piece of evidence, built and declared on its own in a PR (a test with its red, a verification run, a formal check or a named exception).
_Avoid_: ticket (a ticket may hold several slices), task

**Red twin**:
A copy of a checked state model with the guarded bug put back (a constant such as `FIXED = FALSE`, or the before-model), under which the model checker must report that one named rule broken. It proves the rule can fail (ADR 0034, owner 7 Dec 2026).
_Avoid_: mutant model, negative test

**Page session**:
The folder behind one owner page (a review page or a one-question page): its `state.json`, events and thread. The page server's hook and the tick both write it, only through its one locked writer (ADR 0034).
_Avoid_: grill session (for a review page), page state

**Red evidence**:
The fact, read from git, that a test the PR adds failed at the commit that added it for the behaviour (not for a missing import or name) and passes at the head; the PR body's Red section names each test and its failing output.
_Avoid_: test report, coverage

**Time-out**:
A test run stopped because it reached its time limit. It says the machine was busy as often as it says the test hangs, so it is never red evidence and never "fails at the head": it is run again once on a quieter machine, and a second one is a problem that says so (owner, 7 Dec 2026, sf#809).
_Avoid_: timeout failure, hang, red

**Delivery**:
One batch of Orca mail handed to GOD's chat at once; it can hold several mails from several workers (a status mail never wakes anyone, so it rides along with the next mail that does). The dispatcher reads every mail in a delivery, in order (owner, 6 Dec 2026, sf#656).
_Avoid_: message (for the whole batch)

**Stop report**:
Orca's mail "Worker stopped without reporting": a worker's turn ended and no worker_done came. A first stop report with no Waiting note asks the worker once; only a second silent one files a fix issue (owner, 6 Dec 2026, sf#656). A worker no task owns (GOD's worker) is asked once the same way, and a second silent stop goes to GOD's chat, never to a fix issue (owner, 8 Dec 2026, sf#877).
_Avoid_: crash, failure

**Held fix**:
A tick error the dispatcher notes but does not file yet, because an open software-factory PR, or one merged but not yet loaded by the running dispatcher, changes a file named in the error's traceback (an error with no file, such as an Orca message, is held only while the task it names is a factory task in build). The error that comes back once that change runs files the fix issue (owner, 7 Dec 2026, sf#837; ADR 0041).
_Avoid_: snoozed, suppressed

**Gone worker**:
A worker Orca no longer knows: the Mac's Orca has no record of it, or the workspace it ran in was removed. A `run_not_found` on binding a Run is first a wrong record, not a gone worker: the dispatcher re-reads the session from the Mac's Orca, corrects the record and tries once more, and only a session the Mac does not know is gone (owner, 8 Dec 2026, sf#897; ADR 0045). On a status read, a resume or a send alike, the task gets a fresh session briefed from the issue (ADR 0023), logged once, never a fix issue (owner, 7 Dec 2026, sf#837, #843, #844; ADR 0041).
_Avoid_: dead worker, crashed worker, tick error

**Dispatcher Run**:
The one Orca Run on the Mac the dispatcher coordinates every worker through, on every machine (`dispatcher.yaml` names it per machine). It is the only Run the dispatcher binds; the number another machine's Orca shows for the same worker is that machine's own copy and is never recorded or bound (owner, 8 Dec 2026, sf#897; ADR 0045).
_Avoid_: the VM's run, mirror run

**GOD's worker**:
A worker GOD starts itself for ad hoc work (PR triage, merges, ops). No dispatcher task owns it and it reports to GOD; GOD's worker starts add the Waiting note and worker_done lines to its brief in code (owner, 8 Dec 2026, sf#877).
_Avoid_: unknown worker, orphan

**Waiting note**:
A status whose subject starts with "Waiting:", sent by a worker just before it ends a turn to wait on a long run; a stop report for that worker in the next 6 hours is no news. It counts whether it arrives as mail (brother-vm) or is read from the worker's progress note in Orca, where Orca keeps a Mac worker's status instead of mailing it (sf#877).
_Avoid_: heartbeat

**Package folder**:
The nearest folder at or above a test file that holds its language's manifest (package.json, pubspec.yaml, pyproject.toml, setup.cfg, pytest.ini, tox.ini); the red check runs the test from there (owner, 6 Dec 2026, sf#657). The repository root when none.
_Avoid_: workspace, project

**Not checked**:
A Red slice the red check could not run because the test runner itself is not installed in its package folder; shown on the review page and to the critic, never a reason to send the PR back (owner, 6 Dec 2026, sf#657).
_Avoid_: skipped, passed

**Verifier**:
A fresh agent, never the author, that checks a PR's patch on the real app and reports a verdict for that patch.
_Avoid_: critic, reviewer (when meaning this independent check)

**Fable worker**:
An Orca worker on pi with the model in `roles.animation` (today `anthropic/claude-fable-5-2`), started by a design session or an implementor to build code-heavy animation on the starter's branch; the starter judges and owns the result.
_Avoid_: animation agent, Fable subagent

**Goal brief**:
A Fable worker's prompt, written with the `be-ambitious` skill: the goal beyond the goal, the raw material a top expert starts from, outside judges with what counts as a pass, and missing access named instead of faked; never step-by-step guidance. Example: `sdlc/roles/fable-goal-brief-example.md`.
_Avoid_: spec, instructions

**Code-heavy animation**:
Motion that is mostly code: 2D/2.5D rigs, bones, procedural motion, canvas, CustomPainter, Rive or three.js animation. A CSS transition or a stock widget animation is not.
_Avoid_: motion design

**Owner page**:
A page that waits on the owner: a grill page, a review page or a question page, listed on the waiting list. It outlives the worker that made it (sf#691, owner 7 Dec 2026).
_Avoid_: card, UI

**Page keeper**:
The dispatcher's check, every 30 seconds in its own process beside the ticks (ADR 0036), that every owner page on the waiting list answers from the Mac; it serves a dead page again from its session folder and reopens a dropped tunnel.
_Avoid_: watchdog, monitor

**Workspace**:
The Orca worktree a task's worker runs in, one per task and role. Only the dispatcher's cleanup removes it, and only once its task is closed (ADR 0030).
_Avoid_: worktree (in owner-facing text), sandbox

**Hand sweep**:
Any removal of workspaces by an agent or a person instead of the dispatcher's cleanup; refused for an open task's workspace (ADR 0030).
_Avoid_: cleanup (that is wt-cap)

## Dispatcher code

**Fast tick**:
One pass of the dispatcher over every open task: read the issues, act, write the waiting list. It should start every minute (sf#774).
_Avoid_: poll, cycle

**Loop round**:
Everything the dispatcher's loop does between two fast ticks: the tick, its mail, starting housekeeping and the page keeper when due, the wait, and pulling main.
_Avoid_: iteration

**Housekeeping**:
The slow upkeep every 10 minutes (worktree cleanup on each machine over ssh, the rules sync, install, outcomes, weekly metrics, wiki lint, doctor). It runs in its own process beside the ticks, never between them (ADR 0036).
_Avoid_: maintenance job

**Command module**:
One file under `dispatcher/commands/` holding one `dispatch` command: its name, usage lines, arguments and run function (ADR 0031).
_Avoid_: plugin, subcommand file

**Collision point**:
A line or block every PR of a certain kind has to edit, so two such PRs open at once always conflict (the old one-line import, usage block and command switch in bin/dispatch).
_Avoid_: hotspot

**Pre-merge check**:
The dispatcher reading GitHub's mergeable state for a PR waiting at the merge gate, before the owner's Merge click; a conflict goes back to build (ADR 0031).
_Avoid_: mergeability gate

**Safe send**:
A message to a worker that reports whether it was delivered instead of stopping the tick; the caller does its fallback (ADR 0031).
_Avoid_: try-send wrapper

**Conflict fix**:
The warm worker merging main into an approved PR after the merge gate found a conflict, then pushing a new head that merges on the owner's standing Merge (sf#736, 7 Dec 2026).
_Avoid_: rebase, re-build

**Join**:
A place where a PR's own change and a change main took since meet in a conflict fix: a conflicted hunk in code, named with the main PR on its other side (sf#874, ADR 0045).
_Avoid_: overlap, collision

**Joint test**:
A test that runs a PR's change and the main change it joined together, so a bug born in the merge fails it (owner, 8 Dec 2026, sf#874).
_Avoid_: combination test, integration test

**Clean update**:
GitHub's branch update merging main into a PR with no conflict (ADR 0035); no worker and no test run, and no joint test is asked (owner, 8 Dec 2026, sf#874 Q3).
_Avoid_: auto-rebase

## Machines

**Pinned job**:
Work that must run on the Mac: simulator, signed iOS/macOS build, or the owner's browser or GUI.
_Avoid_: local-only, Mac job

**Orca outage**:
A machine whose Orca runtime does not answer the Mac (`remote_runtime_unavailable`, `runtime_timeout`), so nothing running there can be read or reached; its tasks wait and nothing is filed (ADR 0034, owner 7 Dec 2026).
_Avoid_: tick error, factory bug

**GOD path**:
A file under `~/.orca/bots/god/` that a brief, a role file or a script tells a worker to use (`bin/review-gate.mjs`, `templates/`, `wiki/`); `sf-install --check` names each one missing on a machine (#697), and placement refuses that machine (sf#780, owner 7 Dec 2026).
_Avoid_: Mac path, GOD home file

**Remote worker**:
A worker the dispatcher places on a machine other than the Mac (brother-vm, my-pc).
_Avoid_: VM worker, server worker

**Wiki copy**:
The read-only copy of GOD's wiki that housekeeping syncs to the same path on every other machine, so a brief's `~/.orca/bots/god/wiki/...` pointers resolve wherever the worker runs; the wiki is written on the Mac only (sf#780, owner 7 Dec 2026).
_Avoid_: wiki mirror, synced wiki

**Post-red skip**:
A `skip`, `only` or `xfail` added to a test in a commit after the PR's red commit, so the test stops proving what the red showed; `test-evidence` flags it with the commit and the critic judges it under Bent to pass (sf#780, owner 7 Dec 2026).
_Avoid_: loosened test
**Account refusal**:
A worker's turn ended because the AI provider refused the model call for that machine's account (a 401 or 403 permission or authentication error, such as "OAuth authentication is currently not allowed for this organization", or the model plugin reporting every account cooling down). The worker and its work are intact; it cannot think until the account works again. It is waited out and resumed, never asked "are you waiting?" and never filed (owner, 8 Dec 2026, sf#881; ADR 0043).
_Avoid_: crash, factory bug, worker ended without worker_done

**Required check**:
The one CI check a repo names as its merge condition (`dispatcher.yaml` `required_checks`; carehub: "CareHub required checks", which sums up Typecheck and changed tests, Lint and Browser journey). The dispatcher merges a PR of that repo (docs-only PRs aside) only when the check is green on the head that merges, or on the owner's word after 4 hours of CI down (owner, 7 Dec 2026, sf#805; 8 Dec 2026, sf#878; ADR 0044).
_Avoid_: status, build, CI passing

**CI down**:
The required check cannot go green because nothing runs it: it (or the jobs it sums up) sat queued 30 minutes with no runner, or the jobs were cancelled or timed out without a step running. Said once per head; the merge waits for a runner or the CI fallback (sf#787), and after 4 hours the owner is asked whether to merge without the check; never a build round (owner, 8 Dec 2026, sf#878; ADR 0044).
_Avoid_: failed check, red

**Baseline commit**:
The commit that makes a UI PR's reviewed after-screens the screen baseline, pushed on the PR branch after the owner's Merge. It is a new head, so the merge waits for its own required check (owner, 8 Dec 2026, sf#878).
_Avoid_: golden update
