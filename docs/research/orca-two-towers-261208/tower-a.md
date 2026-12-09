# Tower A: Orca as shipped

Worker task_06795cbcdd14, 8 Dec 2026; Orca 1.4.290; software-factory main 5d232e0.

## Verdict

Build the factory as **one Orca bot, "Factory", plus about 1,200 lines of our own code**. Today's dispatcher, god/, bin/ and libexec come to 23,244 lines.

- **Factory is the coordinator of every workflow worker and the owner of every task's Orca item.** Orca already does what most of our code re-implements: it starts workers on any paired machine, wakes the coordinator on each worker report, reopens a gone worker when it is sent a message, keeps workspaces while bot work is active, waits on PRs (`watch-pr`) and shows Needs you. Factory's agent turn does one thing: it runs `factory on` on each message.
- **The GitHub issue holds the task's state and the owner's decisions.** The Orca item holds the links (worker, PR, page) and the Needs-you flag. Nothing else holds state.
- **One page server runs on the Mac** (launchd). It serves every owner page by task id and turns each click into one Orca message to Factory.
- **GitHub merges.** Auto-merge waits for the required checks. Stacked PRs are PRs based on another PR's branch, and GitHub retargets them to main when the base merges.

Root cause of the 6–8 Dec failures: our own coordinator (a launchd tick) spoke as `--from bot:GOD`, an identity shared with GOD's chats, each bound to a different Run (`stable_pane_required`, `consumer_fenced`, `run_not_found`). On top we kept copies of Orca's state (Needs-you mirror, worker ledger, page keepers, worktree caps), so every fix was a fix of one copy drifting from another. With its own coordinator identity and no copies, those bug families have nothing to act on.

## 1. The setup

```
 Owner ── chat ──> GOD bot (Haiku)          Owner ── clicks ──> Chrome page (Mac page server, launchd)
                    │ god work / idea / status                      │ 1) gh issue comment (decision on record)
                    │                                               │ 2) orca orchestration send --to bot:Factory --item n
                    ▼                                               ▼
           gh issue create ─────────────►  Factory bot (Haiku; one rule: run `factory on`)
           send --to bot:Factory               │  advance(task, event)  -> GitHub label/comment
                                               │                        -> orca bot item set/link
                                               │                        -> orca orchestration worker-start [--on vm] --item n
                                               │                        -> orca orchestration send --to dispatch:<id>
                                               │                        -> orca automations watch-pr <pr> --bot Factory
                    ┌──────────────────────────┼──────────────────────────────┐
                    ▼                          ▼                              ▼
         Design worker (Opus, Mac)     Build worker (Opus, Mac / brother-vm / my-pc)   GitHub
         grill-with-ui session files   branch, PR, CI green, review page               auto-merge, checks,
         -> page server                -> worker_done --file review.html (Orca copies   pr_merged / conflicted /
         worker_done = spec approved      it to the Mac)                                ci events -> watch-pr -> Factory
```

**The owner's path**

1. Idea to GOD: `god idea` files the issue (`state:design`) and hands off to Factory, which adds the item (`orca bot item add --link <issue>`), starts the design worker on the Mac (`worker-start --item n`), sets Needs you with the page link and opens the page in a background Chrome tab.
2. Send on the page: the page server comments on the issue and mails Factory, which forwards to the worker (`send --to dispatch:<id>`; Orca reopens a gone worker) and sets the item In progress, clearing Needs you.
3. **Approve spec**: comment recorded, label `state:build`, Factory starts the build worker where `factory place` picks, briefed from the issue and git alone.
4. CI green: `worker_done --file review.html` (Orca copies it to the Mac); Factory sets Needs you; the review page opens.
5. **Merge**: decision recorded at the PR head; Factory runs `gh pr merge --auto` and `watch-pr`; `pr_merged` wakes it to close the item and issue.

Two decisions, nothing to restart; a conflict, red CI or gone worker becomes a message to the PR's worker.

**Ad hoc path:** `god work` starts an Opus worker reporting to GOD, no label, no gates; work users would see becomes an issue and joins the flow.

## 2. Needs → Orca feature → our code

| Need | Orca feature (exact command) | Our code, only where Orca has nothing |
|---|---|---|
| One chat, three commands | Bot chat: `~/.orca/bots/god` (pi, Haiku), SOUL.md | `god` (≈60 lines; `idea` becomes `gh issue create` plus one `send --to bot:Factory`) |
| Task store, one state per task | Orca has nothing for durable product-task state (a Run "never schedules") | GitHub issue: one `state:` label, decisions as comments (`factory/store.py` ≈120) |
| Moving a task | Coordinator wakes on mail: worker_done, question, escalation, exit-without-report (`stopReason`) | `factory/advance.py`: a pure `advance(state, event) -> (state, actions)` (≈250) and `factory on` to run the actions (≈150) |
| Who coordinates | A bot as coordinator: `orca orchestration worker-start --item <n>`, `send --to dispatch:<id>` | none; the Factory bot's SOUL is 5 lines |
| Workers on any machine | `worker-start --on brother-vm\|my-pc --worktree new-top-level --repo id:<repoId>` | `factory/place.py` (≈40): design runs on the Mac; a build goes to the first machine whose `orca project setups --environment <m>` has the repo |
| Files from a VM worker | `orca orchestration send ... --file <path>` ("copied to that bot's computer") | none |
| Waiting list and Needs you | `orca bot item set <n> --status needs-you --comment "<one line + page link>"`; `--status in-progress`; `orca bot item link <n> pr:<o/r#n> dispatch:<ctx>` | none beyond the calls in `advance` |
| Decisions on Chrome pages with visuals | Orca has nothing that serves a page with buttons on localhost | `pages/server.py` (≈300): serves grill, review and ask pages by task id from `~/factory-pages/<repo>-<n>/`; Send, Approve, Merge, Send back and Hold each make one `gh` comment and one `send --to bot:Factory --item n` |
| Every Send reaches someone (PR #908) | `send --to dispatch:<id>` reopens a closed worker "or starts fresh with prior context" | Factory forwards; when Orca refuses, the item goes to Needs you with the refusal and two options, never a silent drop |
| No restarting or chasing | Worker exit without worker_done: Orca fails the Dispatch and mails the coordinator. Retries: `worker-start --task <t> --retry-of <ctx>` (circuit breaker after 3) | `advance` answers `stopReason: exited` with one resend |
| Workspaces not removed under open work | Orca cleanup rules (Settings) keep `bot-work-active` workspaces (seen in `orca workspace cleanup report`) | none; delete wt-cap and contain |
| Merge needs his decision; required checks | `gh pr merge --auto --merge` (GitHub), then `orca automations watch-pr <o/r#n> --bot Factory --item <n>` | `advance` merges only after a `decision: merge <head-sha>` comment whose SHA is the PR head |
| Docs-only PRs merge themselves | `watch-pr` reports CI | The worker runs `gh pr merge --auto` itself; one glob rule in the brief |
| Stacked PRs | `worker-start --base-branch origin/<parent-branch>`; GitHub retargets the child when the parent merges; `pr_conflicted` through `watch-pr` | `advance`: on the parent's `pr_merged`, send the child's worker "rebase on main" (≈20) |
| Earned autonomy | Orca has nothing | `factory/trust.py` (≈60): it counts, from GitHub, merged PRs of a kind with no Send back. After N clean merges, one Needs-you question: "Let <kind> merge without the review page?" His Yes is a committed `trust.yaml` line, so each later merge has his standing decision on record |
| Status | `orca bot item list --bot Factory` (status, linked workers, PRs); `orca orchestration worker-list --include-remote` | `god status` prints those two lists and each page's HTTP status (≈20) |
| Accounts; skills | `orca account add` covers claude/codex/opencode/devin, not Pi; `orca skills` serves only Orca's guides | Pi keeps CLIProxyAPI; skills arrive by `git pull` (sf-install). Neither is factory code |
| Tests | — | `advance` is pure, so it gets property-based tests (Hypothesis) over random event sequences, a TLA+ statechart of the six states, spec-probes from the design doc, and tdd only for bug fixes |

## 3. Where we fought Orca, and what replaces each fight

1. **Run binding.** Today: `run-use` before every send (ADR 0004); a launchd tick speaking `--from bot:GOD`; `_fenced_retry`; `stable_pane_required`, `consumer_fenced`, `session_caller_host_boundary` and `run_not_found`. **Replace:** Factory is its own bot, and all its turns run in one chat (`--runs-in chat`). It starts every workflow worker, so it coordinates every Run they live in. We never call `run-use`, and we address workers only by `dispatch:<id>`. GOD keeps its own ad hoc workers. Two identities, no sharing.
2. **Needs-you mirror** (needsyou.py, frontdesk, askrelay, the router sync, and 27 "nudge: needs-you sync" turns on 6 Dec). Orca allows only a bot's own process to write its items. **Replace:** Factory writes its own items inside `advance`, so there is no copy to sync. Workers are linked with `--item`, so Orca's "In progress but nothing is running" nudge has nothing to fire on.
3. **Keepers and resumers** (resume, pagekeeper, the sf#901 lease timers, "worker ended without worker_done"). **Replace:** Orca reports every exit, and a `send` reopens the worker. A page lives in the launchd server, not in a worker's terminal, so it cannot die with the worker.
4. **Worktree removal** (wtcap, libexec/wt-cap, contain, focus): our caps and Orca's rules both removed workspaces. **Replace:** Orca's cleanup rules only.
5. **Other machines** (reach, host, machines, sync, sdlcsync, pages, tunnels, rsync, VM workers asking for Mac files). brother-vm is paired as `ws://127.0.0.1:16768`, a port we have to tunnel. **Replace:** pair brother-vm over Tailscale as my-pc already is (`orca environment add`). Briefs come from the issue, and files reach the Mac by `send --file`. When `worker-start --on` fails, Factory places the work on the Mac and says so on the item.
6. **Merge machinery** (stack, hotfiles, merge waits, critic-decide) → GitHub auto-merge, required checks, `watch-pr`.
7. **GOD's own stores** (items.json, needs-you.json, filed.json, asks, queue.mjs, review-gate.mjs) → Orca items and the issue.
8. **The 10-minute tick** → Orca mail and `watch-pr` wake Factory; nothing guesses what is true.

## 4. Our code: what stays, changes or goes

| Path (lines today) | Fate |
|---|---|
| `dispatcher/steps.py` 349, `ledger.py` 615, `gate.py`, `classify.py`, `fmt.py` | **Replaced** by `factory/advance.py` and `store.py` (6 states, about 370 lines) |
| `dispatcher/workers.py` 855 | **Shrinks** to about 120 lines in `factory/on.py`: worker-start, send, item set and watch-pr, with no binding or retries |
| `askpage.py` 456, `reviewsession.py` 620, `askgrill.py` | **Merged** into `pages/server.py` (about 300) |
| `merge.py`, `prs.py` | About 40 lines inside `advance` (auto-merge, decision SHA check) |
| `trust.py` 119, `stack.py` 281 | **Rebuilt** smaller: trust.py about 60 from GitHub history, stacking about 20 in `advance` |
| `status.py`, `route.py`, `doctor.py` | `god status` about 20; route goes (GOD routes); doctor becomes `orca vm env doctor` plus `orca status` |
| adopt, frontdesk, needsyou, askrelay, pagekeeper, resume, contain, proc, wtcap, focus, hotfiles, redcheck, testrules, plugintest, testevidence, mutation, shouldfix, place, host, reach, machines, sync, sdlcsync, pages, sessions, launchd, spend, selfrun, dryrun, joins, signals, install (part) | **Go** |
| bench, judge, retro, weekly, metrics, outcome, feedback, wiki, fixes, fold, cost-ledger | **Go** (frozen per ADR 0046; can return later as scheduled Orca automations: `orca automations create --bot Retro --trigger weekly`) |
| `bin/dispatch` 2655 | **Goes**; `bin/factory` about 80 (on, status, place) |
| `god/worker/*`, `god/router/*`, `god/extensions/god-router.ts` (2,861 total) | **Go**; GOD is SOUL.md plus `god` |
| `bin/critic-decide` 613 | **Goes**; the brief says "a reviewer when large or risky", which is the worker's own judgement |
| `bin/ship` review-page, `libexec/archify_graph.py`, `review_graphs.py`, `review_assets.py` (about 1,570) | **Stay** as the review-artifact skill's tool, not factory code; it must emit one self-contained HTML file |
| `dispatcher.yaml` | Shrinks to repos, models and machine order (about 30 lines) |
| grill-with-ui `server.mjs` | **Changes** (separate repo): no per-session server; the session folder is served by the Mac page server |

**Expected line count of our factory code:** about 1,200 (advance 250, on 150, store 120, place 40, trust 60, page server 300, bin/factory 80, god 60, SOULs and briefs not counted). That is 5% of today's 23,244, and under ADR 0046's 3,500 target.

## 5. Risks, open questions, and what I could not verify

**Must verify before building (each is a 10-minute live test on a throwaway repo):**
1. **A launchd page server may send `--to bot:Factory`.** PR #908 shows that `send --from bot:GOD --run` works outside a terminal, but not a bot-to-bot handoff from a non-agent process. If Orca refuses, run the page server in a kept-open terminal of Factory's home (`orca terminal create --keep-open`) so it has its own handle.
2. **Factory as a bot never calls `run-use`.** On 8 Dec, GOD's `run-use` failed with `stable_pane_required`. My design assumes `worker-start --item` from the bot's single chat keeps one Run per caller, and that `send --to dispatch:` from the same bot is never fenced. This is the central bet; test it first, with two chats of the same bot.
3. **`worker-start --item` cannot be combined with `--on`** (help text). For VM workers, Factory has to link afterwards with `orca bot item link <n> dispatch:<ctx>`. I have not tested that link for a remote Dispatch.
4. **Orca's Needs-you view across bots.** I did not see whether Orca's Needs-you view lists a second bot's items next to GOD's. If it does not, Factory's items could be made `--for bot:GOD` (still written by Factory), or Factory could be a dedicated chat of GOD (`--chat`).
5. **Haiku running one rule.** Each event costs a Haiku turn (about 10 s), grill Sends included. If that misroutes or is slow, a ~30-line Pi extension can run `factory on` with no model turn (as GOD's router does today).
6. **Orca Cloud GitHub events** (`watch-pr`, `pr_merged`, `ci_finished`) need the Orca GitHub app on every repo. `orca bot list` says "whether each app is installed there is unknown". GitHub auto-merge and required checks must be on in each repo.
7. **`send --file` and `orca artifacts share`** limits for large review pages with images are not documented. The page must be one inlined file.

**Facts that change the setup:**
- **my-pc has no per-repo projects** (`orca project setups --environment my-pc` lists two folders), so builds cannot start there until `orca project setup-clone --environment my-pc` per repo.
- **brother-vm is paired through a local tunnel** (`ws://127.0.0.1:16768`); it answered today, but pair it over Tailscale.
- **Bot webhooks** answer `webhooks_unavailable` on this host, so they cannot carry page events.
- **The owner's own GitHub comments start no bot automation** (Orca: "your own ... comments ... start nothing"). So the page cannot rely on a GitHub comment trigger; it has to mail Factory.

**Open questions for the owner:**
- One worker for design and build (spec stays in context) or two? I recommend two, so a build can go to another machine.
- What earns trust: 5 clean merges per path class (docs, tests, ui, backend)?
- Offer Orca's `--ask/--option` quick replies next to the page link for the two gates, for his phone?

**Not verified:** Orca's bundled docs in the app (I read CLI help and skills only); how `gate-create` gates show in the UI (unused: owner gates are pages plus items); whether cleanup rules check unpushed commits; whether terminals survive an Orca restart.
