# 0046. A simple factory: one store, one advance function, one lease

Date: 2026-12-08. Decided by: the owner ("A GOOD DESIGNED WORKFLOW SOFTWARE SHOULD FEEL SUPER SIMPLE"; "YES PLEASE"; "please do").

## Question
The factory has about 1,170 commits in 14 days, 48 ADRs and about 10,000 lines of dispatcher code for a 6-step flow, and the same families of bugs keep coming back. Do we keep patching, or simplify the core?

## Decision
Simplify, per docs/simple-factory-design.md:
- The GitHub issue is the only store of a task's state (one `state:` label, approvals as comments). GOD keeps no copy.
- One function, `advance(task, event)`, moves a task. The tick calls the same function; nothing reconciles state from several places.
- A worker holds a lease on its task. `release(task)` ends everything the worker created; no sweepers or keepers.
- Two owner gates: Approve spec and Merge.
- One machine (the Mac) until a measured need for more.
- Freeze retro, judge, bench, weekly metrics, outcome, trust, fold and fix filing until 10 tasks in a row reach merge with no manual fix.
- Factory bugs go to an ad hoc worker with a plain PR, not through the factory's own flow.
- The new core is built beside the current tick (strangler), checked with a statechart/TLA+ model, then old modules are deleted one group at a time once nothing calls them.

## Why
Most repeat fixes were drift between stores (GitHub, ledger, git, Orca, page servers, GOD's files, two machines), leaks of long-lived things, and checks of checks. See the retro of 8 Dec in docs/simple-factory-design.md.

## Rejected
- Keep patching each failure with a new rule, sweeper or ADR: this is what produced the current size.
- Rewrite in place on main: too risky while real tasks run.

## Supersedes, in part
ADRs that add a reconciler or sweeper for drift between stores (0023, 0030 workspace, 0033, 0034 outage, 0035 contain, 0036, 0038, 0041) are superseded as each module is deleted; each deletion PR names the ADR it retires.

## GOD stays on Haiku (owner, 8 Dec 2026: "GOD needs to be Haiku")
GOD's job is made small enough for Haiku, instead of moving GOD to a bigger model:
- One command per kind of request: `work "<owner words>"` starts an Opus worker at once (ad hoc, no grill, no owner gate) for anything that is not a product feature; `idea "<owner words>"` files a product task; `status` prints the truth for every task (live or dead page, worker alive, machine) in one table.
- GOD never says "I can't": every request maps to one of those commands. GOD never turns a fix, a check or a "verify" into a design session.
- The judgement (diagnosis, design, root cause) is always the Opus worker's, never GOD's.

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

## ADE landscape check (owner, 8 Dec 2026: "okay agree")
docs/research/ade-landscape-261208.md: the issue -> worktree agents -> review -> merge loop is common (Pogon, Devin, Kiro Crew; bb and Paradev are open source and run Pi). No product covers the design session with an in-app prototype, the visual review page, earned per-kind auto-merge and Pi on our own machines together. Decision: keep our thin core on Orca and Pi; adopt no product. Borrowable ideas (Pogon's 3-round CI fix cap and Mac-VM move, Claude Approvals' risky-path file, Devin's stacked-PR grouping, bb's warm worktrees, Kiro's proof cards) are not decided; each comes back to the owner as its own question.

## Review pages are built on the Mac from GitHub (owner, 8 Dec 2026: "agree")
Replaces round 3 decision 3's "the Mac copies the page from the worker's machine". The build worker, on any machine, pushes its branch and writes its notes for the page in the PR description (what changed, which parts of the system, what it verified). On its worker_done, the Mac builds the review page itself with `bin/ship review-page` from the PR's diff and description at that head; UI work is built on the Mac, so its before/after screenshots are taken there. The one launchd page server on the Mac serves it. Nothing is copied between machines, and a page never depends on the worker's machine or on a worker being alive. The page itself never goes on GitHub; only the PR description does.
Clarified (owner, 8 Dec 2026, asking whether the page build is cheap and whether UI checks are done twice): building the page on the Mac is code only (`bin/ship review-page`), no model and no extra worker. The implementor's own UI checks (impeccable, the ui gate, the three-width look) are not redone: UI work runs on the Mac, so the page builder uses the screenshots the implementor already took in its Mac worktree, listed in its screens.json. Only a missing screenshot is taken by the builder script, never judged again by a model.

## Grill pages too live on the Mac (8 Dec 2026, following the owner's question "what about the grilling page?")
The design worker always runs on the Mac (round 2 decision 1), so its grill-with-ui session folder, research panel and prototype (built inside the real app, on the Mac) are on the Mac too. The same launchd page server that serves review pages serves every grill and one-question page from its session folder by task id; grill-with-ui no longer starts a server per session. A page therefore outlives its design worker: when the worker has stopped, a Send still reaches Factory, which messages the worker and Orca reopens it with its context. Only build workers go to other machines.

## CI is not a blocker (owner, 9 Dec 2026: "WE already decided that CI isn't a blocker, if it's stop working we do those in our Mac or VM")
Corrects round 3 decision 2. The merge step and any deploy never wait on GitHub CI alone. When CI is green at the head, use it. When CI is stuck, queued, cancelled or the runner is down, the same checks run on the Mac or a VM against that exact head (the repo's own test, typecheck and lint commands), and their result, with the command and its output, is recorded on the PR as the check. A red result on our machine is a real failure; "CI did not run" never is. Deploy follows the same rule.

In code (`libexec/ci_checks.py`, `bin/ci-local`; one function, `bin/dispatch ci_green`, read by `self_merge`, `trusted_merge` and the pre-merge `stale_or_red`): a head's checks are green (all green: used), red (a FAILURE or ERROR conclusion: blocks, and no local green hides it), wait (CI young, or the local run going) or stuck (no checks, cancelled, timed out, no runner, or queued over 30 minutes). Stuck starts `bin/ci-local` detached on the exact head, which runs the repo's `local_checks` (`sdlc/merge-checks.json`; else the steps of its `ship.json`) in a detached worktree, stops at the first red, posts the commit status `local/ci` on that head (so the next read sees it) and one PR comment with each command and its output, and keeps the result per head (`<state>/ci-local/`). A command that cannot start here (rc 126/127, no checkout, none configured) is not a red result: it says why and waits. A new head is a new run. No dispatcher step deploys; `bin/` and `libexec/` have nothing that waits on GitHub CI for a release.

## A page Send is an Orca message, and it moves the item (owner, 9 Dec 2026: "okay agree yes")
The owner asked: "I always thought that grill-with-ui messages/approval will get sent as a plain message onto an Orca thread". Before this, a Send was posted to the page's own server, saved to `events.jsonl`, and reached Orca at most as a pointer. It was lost when that server was down, sat unread when the pointer failed, and never cleared Needs you.
1. A Send's answers go into the Orca message itself, to the design worker's dispatch (to Factory when the worker is gone), so Orca's mailbox holds them until they are read.
2. The same Send moves the task's Needs-you item to In progress, with his answer as its comment. Done or the next question follows when the worker acts on it. If Orca refuses item writes from the page server, the Send goes to Factory as a message and Factory moves the item.
3. Every page is served by the one launchd page server at localhost:8765, with a fixed address. The page keeps unsent text and sends it again when the server answers.
4. The minute loop delivers any Send that was saved and not yet delivered.
Proof required before it is called done: a real grill page Send arrives in Orca with his words, and its Needs-you item clears.

## Nothing waits on the owner unseen; sweeps go to a Factory chat (owner, 9 Dec 2026: "agree")
The owner: "any request of mine should be resolved, end to end, if need me it should always ask for my attention, no work sitting in background needing something from me without raising up. There are 100+ threads I can't manage them all"; "PR hasn't got approve should ask for my approval, grilling sessions hasn't grill should ask for my grill".
1. One minute check, plain code in GOD's process (it holds the bot token), reads GitHub and Orca and holds one rule for everything open: someone is working on it, or it is in Needs you with a working link. A PR without his Merge (not docs-only) gets its review page and "Merge?"; a grill session with open questions gets its page; a request with no live worker and nothing asked of him gets a worker from its draft PR; an idle worker waiting on nothing is told to finish or ask, or replaced on its branch; a dead page is served again; anything answered, merged or closed leaves Needs you. Haiku only where a worker's last message must be read. He accepts some wasted Haiku turns: "Haiku is cheap enough that I can consider that to near-free".
2. The first pass puts the backlog on one Chrome page grouped by repo, each row with what is asked and the recommended answer, approvable one by one or per group; after that, items arrive one at a time.
3. Requests over several projects, sessions, PRs or machines go from GOD (`god sweep`) to a new Factory chat on Opus. A bot chat is the coordinator Orca allows to start workers on any machine, resume them and write items; a plain worker is refused all three (seen 9 Dec). One Factory chat will run the core; the others only coordinate workers and never run-use.
Proof: the 9 Dec backlog (4 grill pages and 4 Merges on my-pc, carehub's open PRs) all in Needs you or worked on; a killed worker restarted; an answered item leaving Needs you; three sweeps through GOD (resume all red sessions, merge all carehub PRs, stale PRs in every repo) each closing with every row resolved.

## GOD is an out-of-the-box Orca bot on Haiku that does not do the work; big jobs go to an Opus Factory chat (owner, 9 Dec 2026)
The owner: "Let's work backward. Starts from the ootb Orca bot, and remove Just the thing so prevent it from doing the actual work, leading to the context pollution. Just that, don't remove too much thus leading to dumb bot"; then "agree on the recommendation: keep the haiku".
Why: the locked GOD (only its own commands) could not look anything up or steer a worker. The earlier full-tool GOD investigated at length and improvised, for example a grill restart sent to the wrong machine and a Sonnet worker it started itself.
1. GOD runs on Pi's own system prompt plus Orca's bot instructions, with Pi's `read` and `bash`. It looks things up briefly, starts and steers workers on any machine, answers worker questions, and keeps its items.
2. One guard in GOD's extension blocks doing the work: editing or writing files, git commit, push, merge or rebase, `gh pr merge` or `gh pr create`, builds and tests, writes into ~/Workspace, more than 12 look-up calls in one turn (acting on workers and items is always allowed), and any tool output over 6000 characters, which is cut. Each block names the handoff: `god work` for one job, `god sweep` for many.
3. GOD stays on Haiku. A job over many projects, PRs or machines goes to a new Factory chat on Opus (`god sweep`). A one-thing job goes to one worker (`god work`): Opus at first, Sonnet at high effort since 10 Dec 2026 (owner, cost decision; `dispatcher.yaml` `worker.roles.request`).

## Round 4: the minute check, the backlog and the switch to GOD (owner, 9 Dec 2026: "agree all")
1. Factory takes sweeps only. The core and the minute check run as code in GOD's process; no Factory chat runs the core (this replaces round 3's "exactly one Factory chat runs code").
2. Sweeps are recognized in code (`god work` sends "all/every ... sessions, PRs, repos, machines" to `god sweep`). GOD's model is the backup.
3. Idle workers: the check is plain code. A worker that reported done, has its PR merged or its issue closed is released, never nudged. A worker waiting on a background job, a question or an owner page is left alone. A worker idle for 15 minutes with open work and nothing to wait on gets one message: "finish, or say what you need". If it is still idle 30 minutes later, a new worker continues from its branch or draft PR. After two replacements the task goes to the owner's Needs you with the last error. At most one nudge per stall. The owner asked "is this token costly? what if it's done?"; the check costs no tokens, and a finished worker is never nudged.
4. The first pass shows the backlog on one Chrome page grouped by repo. Each row has a recommended answer and can be approved alone or with its group. After that, items arrive one at a time.
5. A thread with no answer from the owner for 7 days is parked: it leaves Needs you and goes to a Parked group with a Resume button. Its issue and draft PR stay open, and nothing is closed.
6. A sweep with many decisions for the owner raises one Needs-you item that links one page, laid out like the backlog page.
7. The owner switches from his builder session to GOD for everything once these pass, each shown with evidence: a grill page Send that reaches Orca and clears Needs you; the minute check proven on the 9 Dec backlog; a worker killed on one machine mid-job that continues on another with no commit lost; and the three real sweeps through GOD. Single jobs already go to GOD.

## The minute check borrows two ideas (owner, 9 Dec 2026: "okay agree")
From agy's built-in swarm stall monitor and Codex's `/goal`, compared on 9 Dec:
1. **Stall causes, not only idle time.** Besides "idle with open work", the check looks for a result that went to nobody (a worker_done or an answer that no live session received) and a question nobody answered (a worker waiting on an ask, or an owner page answer that never reached its worker). Each gets one message to whoever can act. (Correction, 9 Dec: the paino ask f7efb9e5eb first given here as an example was delivered. The page answer at 15:52:38 reached the worker as msg_8fed11463346 and it applied it in 68991ef0. The report that it was still waiting came from its 15:38 turn, read after the answer.)
2. **A token budget per request**, like Codex's goal budget. A request that goes past its budget stops getting automatic restarts and goes to Needs you with what it spent.

## Cutting Claude use: one job per worker, a budget per request, fewer restarts (owner, 9 Dec 2026: "okay please do these")
The owner saw 14% of the Claude limit used in a few hours. `bin/cost-ledger` on the Mac for 9 Dec from 07:00: $544 at API prices, 169 sessions, 7,432 turns. Opus workers were 81% of it. Turns with more than 100k tokens of context cost $423, because each turn re-reads the whole context. Cache rewrites in the middle of a session (restarts, and waits longer than the cache lasts) cost $74. No session was looping.
1. **One job per worker.** A new job gets a fresh worker with a short brief. A running worker gets more only for a follow-up on its own job. A multi-step job ends its worker when a step lands; the next step starts fresh from the branch, the issue and a handoff note. This replaces "resume a cache-warm worker on the same repo" in ~/AGENTS.md.
2. **A budget per owner request.** The dispatcher's per-task cap (`max_spend_usd: 60`, #652) also applies to owner requests, counted with cost-ledger. Past it, the request stops restarting and goes to Needs you with what it spent.
3. **Fewer restarts.** The minute check nudges once and replaces only dead workers (round 4); a replacement starts fresh from the branch, never by resuming the old long session.

### Refinement: when reusing a worker pays (owner, 9 Dec 2026: "okay agree")
The owner asked whether reusing a warm worker had backfired. The cache lasts about 5 minutes. After that, the first turn rewrites the worker's whole context, about $2 for 300k, before any work. Every later turn also re-reads the old history. Measured on 9 Dec: a turn costs $0.05 under 100k of context and $0.11 at 300–400k, so size roughly doubles the price. The main driver is the number of turns, about 9,750 over the three machines. So:
- Reuse a running worker only for a follow-up on its own job, best while it is still active. Anything else gets a fresh worker.
- The minute check records turns and dollars per request (cost-ledger), so the kinds of job that use the most can be seen and cut.
- Small changes get fewer reviewer and critic rounds.

## Sonnet builds, Opus reviews every PR, at most 3 rounds (owner, 9 Dec 2026)
The owner: "having a worker from already ticket splitted & spec written for Opus is unnecessary. 1. implementor is Sonnet 2. Opus review is a must, max 3 rounds. Opus reviewer is still reviewing all, from UI flow to any non-UI flows. This should feel close to any other SF configurations out there. no more inventing new patterns".
- The build step's worker is Sonnet at high effort (`roles.build` in dispatcher.yaml; owner, 9 Dec 2026: "Sonnet at high please"). Design sessions, prototypes and diagnosis stay Opus.
- Every PR gets a review by a fresh Opus worker, never the implementor's own child. It reads the PR diff against the spec and checks the flows the change touches: for UI, the screens and the user flow, driven in a browser or the app with screenshots; for anything else, the workflow and data flow. Its findings are a normal GitHub PR review: "request changes" lists the Must-Fix items, "approve" means none are left.
- Request changes sends the PR back to the Sonnet implementor, and the same reviewer reviews the new head. After 3 rounds the merge gate opens anyway, and the review page shows what is still open.
- This is the usual writer and reviewer loop, kept in GitHub's own PR reviews. It replaces critic-decide (the implementor judging big or small), the optional critic, and the "second critic only for tenant, money or screens" rule.

## Replacing a dead worker (owner, 9 Dec 2026)
After two workspaces appeared for carehub-1179-prototype, the owner said "MUST BE FIXED", then: "if fail continuously, then remove the dead one and spawn new one".
1. A dead worker is retried in its own workspace with Orca's `worker-start --task <t> --retry-of <old dispatch>`.
2. If the retry fails again (stop after the second failed retry): save the dead workspace's uncommitted and unpushed work to the task branch, pushed. Then remove the dead workspace and stop the dead dispatch. Then start one new worker on the same branch, on the least-loaded machine.
3. A task and step never has two workspaces at once. If the save fails, nothing is removed, and the task goes to Needs you with the error.
4. Every start for one issue and step goes through one Orca task, so Orca's own one-dispatch rules act as the lock.

## Back to the 5-minute prompt cache (owner, 9 Dec 2026: "switch")
On 4 Dec (item 179) every Pi session on the Mac and brother-vm was set to the 1-hour cache (`~/.pi/agent/extensions/cache-retention-long.ts`), because workers waited minutes to hours. The owner remembered that 1-hour cache writes cost more. They are priced at 2x the input price, against 1.25x for the 5-minute cache.

Measured on 9 Dec over the Mac's sessions:
- 54.9M tokens were written to the cache.
- 26.3M tokens were read after more than 5 minutes idle. Only the 1-hour cache keeps those warm.
- In base-input units that is 259M with the 1-hour cache and 248M with the 5-minute cache, so the 1-hour cache cost about 4% more.

The case for it also ends here: workers are nudged within a minute of stopping (Orca's alert), one job per worker, and no session stays open.

The extension is moved to `~/.pi/agent/extensions-disabled/` on both machines. Sessions started from now use 5 minutes. Correction to "Cutting Claude use": the earlier "the cache lasts about 5 minutes" was wrong while the 1-hour setting was on. Measured on the Mac on 9 Dec, the cache was warm after 5 to 15 minutes idle in 87% of turns, after 15 to 60 minutes in 61%, and after 60 minutes in none.

The owner then decided against splitting by session kind (9 Dec 2026: "no split. KISS: 5m"). Every session on every machine uses the 5-minute cache, including his own chats. The 8 Dec study found the 1-hour cache cheaper only there (`~/tmp/god-cache-retro/results.md`).

After the session audit of 9 Dec 2026 (181 sessions: 122 finished, 28 waiting on the owner with only 3 in Needs you, 4 stuck with nobody nudging them), the owner said "agree" to two things. GOD is the coordinator of every worker, and its extension relays in code, so no worker sits in a Run that nobody reads. The minute check is built next, and it must sort that audit (`~/tmp/session-audit/all.json`) the same way.

The minute check runs as its own launchd job, not inside GOD's chat processes, and acts as GOD, the coordinator of every worker (owner, 9 Dec 2026: "okay agree"). It is plain code with no model, so the check costs no tokens. A model is paid only when the check wakes one: a nudge is one worker turn, a replacement is one fresh session. It nudges a worker once, and only when the facts say it is stuck.

## Tokens before Orca features (owner, 10 Dec 2026: "If we use a feature of Orca that waste token unnecessarily while we can use deterministic code, we USE CODE. TOKEN SAVING PLEASE")
"Embrace Orca" means using its state and commands: items, Needs you, worker-start, --retry-of, cleanup rules, mail. It does not mean using an Orca feature that runs a model when plain code can do the same job. So:
- No Orca automations for routine work. Each run starts an agent.
- Anything that reaches GOD's model and needs no judgement is handled in code in GOD's extension before the model sees it: a worker_done closes its item, a stopped or failed worker is restarted in place with --retry-of, and Orca notices that ask for no action are dropped.
- A model runs only for the owner's words and for a worker's question that needs a decision.

## Factory off (owner, 10 Dec 2026: "remove all")
The owner paused GOD and switched the factory off: the token cost was too high ("we burn 43% of token in just 1 day"). Planning and review now happen in his own Mac session, and heavy work goes to VM workers. Nothing wakes workers. grill-with-ui is sunset; review pages and prototypes stay. Everything removed is saved in `~/Archive/factory-off-20261210/` (turn-on.sh puts it back), and the code as it was is tag `factory-on-20261210`.
