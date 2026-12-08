# Tower B: "From our struggles" (8 Dec 2026)

## Verdict
Most fights came from one mistake: **many processes acted as Orca's coordinator**. The launchd tick, the loop terminal, 31 GOD chats, page servers and ssh scripts all drove the same Runs. `consumer_fenced`, `stable_pane_required`, `run_not_found` and `session_caller_host_boundary` are Orca refusing that. Our cure (`run-use` before every send, ADR 0004) caused more of it: Orca says `run-use` "keeps only the Run it names", so each rebind fenced the other caller sharing `bot:GOD`.

The second mistake: **we rebuilt what Orca ships**: resume, workspace cleanup, Needs you, machine reachability, worker supervision.

**The setup:** GOD is the only Orca caller that starts, messages or stops workers, through code in GOD's router, never the Haiku model. A task is one GitHub issue (what was decided) and one GOD item (whose turn, its workers, its page). Things move only on events Orca or GitHub already deliver: worker mail, the page server's handoff, GitHub automations, `watch-pr`, one-time reminders. No tick, keeper, sweeper or reconciler.

Orca truly lacks three things: owner pages with buttons, port forwarding, and a non-bot writer of items. We design around them: pages, design sessions and UI builds stay on the Mac, and only GOD writes items.

Our code goes from about **23,100 lines** to about **1,900 lines of core**, plus about 1,400 lines of review-page builders we keep.

## 1. The setup, and the owner's path through it

```
 Owner ──chat──▶ GOD bot (Haiku; router code in GOD's Pi process = the ONLY Orca coordinator)
   ▲                │  god idea | god work | god status        advance(task, event) ◀── every event
   │                │                                              │
   │   Orca Needs you (GOD items: one per task,                    ├─ worker-start --item <n>      (Mac)
   │   status + link to page) ◀── item set (router)                ├─ worker-start --on <server>  (brother-vm, my-pc)
   │                                                               │    + bot item link <n> dispatch:<ctx>
   │   Chrome tab (background) ◀── Mac page server (launchd,       ├─ send --to dispatch:<ctx>    (resume = Orca's)
   └── Approve / Send / Merge ──▶  one process, pages by task id) ─┤
                                     │ gh issue comment (decision on record)
                                     │ send --to dispatch:<ctx> --from bot:GOD   (comment → worker)
                                     └ send --to bot:GOD --type handoff --item <n> (decision → advance)
 Events into GOD's chat: worker_done / ask / escalation (Orca mail), page handoffs,
   automations --bot GOD --on github.pr_merged | ci_failed | pr_pushed (in=<repos>),
   watch-pr <pr> after Merge, automations --once --by (retry later), Orca's own
   "In progress but nothing is running" nudge on an item.
 Store: GitHub issue (state:<x> label, approvals as comments) + git/PR.
 Cleanup: Orca's hourly workspace cleanup (keeps "bot work still active"); closing the item ends it.
```

**Primary path:**
1. "idea: X" to GOD: `god idea` files the issue (`state:design`) and item #n. The router starts an Opus design worker on the Mac with `--item n`.
2. The worker runs grill-with-ui in the page server's folder and reports "page ready". The router sets #n to Needs you with the link; the page opens in a background Chrome tab.
3. Every Send goes to the worker (PR #908). **Approve spec** writes `approved:spec` and hands off to GOD. `advance` sets `state:build`, starts the implementor (Mac, or `--on` a server for non-UI work), item In progress.
4. On the implementor's `worker_done` (PR plus page bundle), `advance` picks the first that applies: docs-only → auto-merge; trusted kind → merge under his standing grant; else → review page and Needs you.
5. **Merge** writes `approved:merge @<head>`, runs `gh pr merge --auto --merge --match-head-commit <head>` and `watch-pr`. On `pr_merged`, `advance` sets `done`, stops workers, closes the item; Orca's cleanup removes the workspace.

**Ad hoc:** `god work` starts an Opus worker linked to an item at once. Any Orca refusal reaches the router as an escalation and becomes a `god work` worker with the error text. No path ends in "no".

## 2. Every need → what covers it

| Need | Orca feature (exact command) | Or: Orca has nothing → our smallest code |
|---|---|---|
| idea → design session | `orca orchestration worker-start --item <n> --worktree new-child --repo name:<r> --agent pi --model anthropic/claude-opus-5-5 --effort medium --spec-file <brief>` | `god idea`: `gh issue create` + `orca bot item add` (about 30 lines) |
| Grill page in Chrome | Nothing: no hosted interactive page, no port forward (`orca ports` only lists) | One Mac page server under launchd, by task id; grill-with-ui keeps its UI (about 250 lines) |
| Approve spec / Merge reach the flow | `orca orchestration send --to bot:GOD --type handoff --item <n>` (works from outside Orca, PR #908 live test) | The page server writes the decision comment, then hands off (inside the 250 above) |
| Every Send reaches the worker or GOD, clears Needs you | `orca orchestration send --to dispatch:<ctx> --from bot:GOD`, falling back to `--to bot:GOD`; `orca bot item set <n> --status in-progress` | Keep PR #908's `deliver()` and drop its Needs-you plan |
| Needs you | `orca bot item set <n> --status needs-you --comment "<line + link>"` | Written only by `advance`, at the transition |
| Build by Opus | `worker-start --item <n>` (Mac) or `worker-start --on <server> --worktree new-top-level --repo id:<repoId>` + `orca bot item link <n> dispatch:<ctx>` | Brief writer, issue → spec file (about 120 lines) |
| Resume a worker, warm or cold | `orca orchestration send --to dispatch:<ctx>` (Orca reuses, reopens, or starts fresh with prior context) | Nothing |
| A worker died or stopped silently | Orca escalation with `stopReason` to the coordinator; `worker-start --task <t> --retry-of <ctx>` | Nothing |
| A worker went quiet (lease) | Orca's item nudge: "In progress but nothing is running for it" | Nothing |
| Account refusal: wait, then resume | `orca automations create --bot GOD --once --by <+15m> --prompt "resume <ctx>"` | Nothing |
| Review page | Orca has nothing | Keep `bin/ship review-page`, `review_graphs`, `archify_graph` |
| Merge with his decision on record | `orca automations watch-pr <owner/repo#n> --bot GOD --for 2h`; GitHub `gh pr merge --auto --match-head-commit` waits for checks | No `approved:merge` → a question page, never a dead end (about 60 lines) |
| Docs-only merges itself | GitHub auto-merge | File-list check citing ADR 0018 (about 20 lines) |
| Stacked PRs | Starting on the base: `worker-start --base-branch origin/<base>`. Base merged: GitHub retargets the child PR when the base branch is deleted. Base moved: `automations --on "github.pr_pushed in=<repos>"` → `send --to dispatch:<child>` "merge your base" | Edges only from GitHub's native blocked-by links; drop the prose parser (about 60 lines) |
| Earned autonomy | Nothing | A `trust:<kind>` grant he gives once on a page; `advance` counts his clean merges of that kind via `gh` at decision time, no store (about 60 lines) |
| Other machines | `worker-start --on`, `send --to dispatch:`, `worker-list --run <r> --include-remote`, `orca project setups --environment <id>` | Design and UI work go local; the rest to the first `ready` server in `dispatcher.yaml`; a refused start goes local (about 40 lines) |
| GOD: three commands on Haiku | Bot chat; `orca bot item list` = open design sessions | `god` (93 lines) and SOUL.md stay |
| Pages never die | Nothing | launchd keeps the one server up (the OS, not our keeper) |
| Cleanup | `orca workspace cleanup` (hourly; keeps "bot work still active", uncommitted work); `worker-stop` closes agent terminals and helpers | No detached servers on workers |
| Root cause, no fix floods | Escalations reach one place | An Orca refusal → one `god work` worker with the error; no `fixes.py` |
| Testing | Nothing | Brief lines and `~/AGENTS.md`; `advance` is pure: a TLA+ model plus property tests over (state, event) |

## 3. Every place we fought Orca, and what replaces the fight

| # | Fight (evidence) | Did Orca already offer it? | In this design |
|---|---|---|---|
| 1 | Rebinding the Run before every start and send: ADR 0004, `workers._bind` / `_fenced_retry`, commits 9110db3 and 5a48e7e. "consumer_fenced" appears 24 times in GOD chats; replies to brother-vm workers failed for a day (8 Dec) | **Offered.** One coordinator; "a later run-create keeps your earlier Runs ... pass --run"; `run-use` "keeps only the Run it names" | GOD's router is the only caller. It never runs `run-use` or `run-create` and only passes the `--run` a receipt printed |
| 2 | Tick outside Orca: launchd as `bot:GOD` (1172c40), loop terminal (df22b6b), `stable_pane_required` (#807), ADRs 0036/0037 | **Offered:** mail and automations wake the coordinator | No loop |
| 3 | Run id from another machine's Orca (`run_not_found`, ADR 0045); `--environment` stop refused (`session_caller_host_boundary`), so stop went over ssh (`workers.stop`) | **Offered:** "--on selects only the worker server; the Run ... remain[s] on the current Orca"; `worker-stop --dispatch` from the coordinator | Record only `ctx_` ids. Stop and send without `--environment` or ssh |
| 4 | Needs-you mirror: `needsyou.py`, the router's file watch, the "nudge: needs-you sync" automation (7 nudges in 16 minutes on 6 Dec), `frontdesk`, `adopt`, `askrelay`, `queue.mjs` | **Partly.** Items with `--status needs-you --ask --option` are Orca's. Only a bot chat may write them, which Orca truly lacks | GOD writes the item at the transition. Nothing syncs |
| 5 | "In progress but nothing is running" nudges (6 Dec); 27 "You have 1 message" in a row (8 Dec) | **Offered:** an `--item` worker counts as running | Every worker linked; the nudge then means a real stall (our lease) |
| 6 | Resume rules: `resume.py`, ADR 0014/0019 warm-or-cold, the `handedOnTo` walk, fresh starts on "cannot be resumed (consumer_fenced)" | **Offered:** `send --to dispatch:` reopens or restarts with context | Deleted |
| 7 | Workspaces removed under open tasks: `wt-cap` (449 lines), orphan rule, hooks refusing `worktree rm`, ADR 0011/0030/0038, `selector_not_found` for critics | **Offered:** Orca's hourly cleanup already keeps "bot work still active" (7 rows today) and uncommitted work. We ran three cleaners: Orca's, ours, and agents' hand sweeps | Only Orca's cleanup. A task's workspace lives while its item is open |
| 8 | brother-vm leaks (85 grill servers, swap full): `contain`, `proc`, ADR 0035 | **Partly:** `worker-stop` closes agent terminals; detached daemons are not Orca's | No daemons on workers; `contain` goes |
| 9 | Pages dying, page keeper, ssh tunnels (3df2da5, 8c29ea4), `orca-opener`, zombie listeners (ADR 0033), "127.0.0.1:44497 can't be reached" | **Truly lacking:** no hosted interactive page, no port forward | One Mac server under launchd; design sessions on the Mac; no tunnels |
| 10 | ssh reach checks, outage lines, ADR 0034 (one outage filed 8 issues) | **Offered:** a refused `--on` start is the answer; remote stops relay home | Refused start goes local |
| 11 | VM workers asking for Mac files (carehub#1245) | **Offered, ignored:** "keep ... paths of files that exist only here out of the spec" | Brief from issue and git only |
| 12 | rsync of skills per tick (`sync`, `sdlcsync`) | Nothing | `git pull` by `sf-install` |
| 13 | Account refusals filed as bugs (ADR 0043) | **Offered:** escalation + `automations --once` | Reminder, then resume |
| 14 | `merge.py` pre-merge check, update-branch, `stack.py` polling, `hotfiles` | **Offered:** `watch-pr`, `github.pr_pushed`/`pr_merged`; GitHub auto-merge and retarget | About 120 lines |

## 4. Our code: what stays, changes or goes

**Stays:** `god/bin/god`, `god/SOUL.md`, `bin/ship` review-page, `libexec/review_graphs.py`, `archify_graph.py`, `review_assets.py`, `bin/worktree-tidy`, `spawn-gate.sh` (Orca has no capacity gate).

**Changes (rewritten small):**
- `dispatcher/steps.py` + `ledger.py` + `gate.py` + `classify.py` → `advance.py` (about 450 lines: six states, pure `advance`, and `release`).
- `workers.py` (855) → about 180 lines: start, send, stop, link. No bind, retry, warmth or containment.
- `merge.py` + `prs.py` → about 120 lines: auto-merge, docs-only, trust count.
- `stack.py` → about 60 lines.
- `reviewsession.py` + `askpage.py` + `askgrill.py` (1,246) → one page server, about 250 lines.
- `god/extensions/god-router.ts` + `router/core.mjs` + `tools.mjs` (486) → about 220 lines: mail → `advance`, no watch.
- `install.py` (603) → about 150 lines: launchd for the page server, `automations create`, and the Orca cleanup check.
- `bin/dispatch` (2,655) → a CLI of about 250 lines.
- `critic-decide` (613) → about 100 lines.

**Goes:**
- Mirrors: `needsyou`, `frontdesk`, `adopt`, `askrelay`, `god/worker/queue.mjs`, `review-gate.mjs`.
- Keepers and sweepers: `pagekeeper`, `resume`, `contain`, `libexec/contain`, `proc`, `wtcap`, `libexec/wt-cap`, `god/worker/ops/wt-*`, `focus`, `libexec/orca-opener`, `launchd.py`, `loop/` (the tick).
- Machines: `host`, `reach`, `machines`, `place`, `sync`, `sdlcsync`, `pages`, `god/worker/lib/place.mjs`, `launch.mjs`.
- Routing guesses: `route`, `sessions` (open design sessions = `orca bot item list`), `fold`, `joins`, `fixes`.
- Checks of checks: `redcheck`, `testrules`, `mutation`, `testevidence`, `plugintest`, `shouldfix`, `hotfiles`.
- Frozen (ADR 0046): `bench`, `judge`, `retro`, `weekly`, `metrics`, `outcome`, `feedback`, `wiki`, `trust` (its job moves into `advance`).

**Expected size:** about 1,900 lines of core plus about 1,400 of kept page builders, against 23,079 today. Tests: the TLA+ model of `advance`, property tests over event sequences, one end-to-end run per path.

## 5. Risks, open questions, what I could not verify

**Must verify before building:**
1. **`--item` cannot combine with `--on`** (help text). I assume `orca bot item link <n> dispatch:<ctx>` works for a remote dispatch. brother-vm's cleanup may not know Mac items; if not, `release(task)` runs `orca worktree rm --environment <server>` once at close (the lease ending, not a sweeper).
2. **The consumer_fenced cause is inferred** (Orca's `run-use` text, ADR 0004, sf#625 "the chat rebound it"). Test: three workers from GOD's chat with no `run-use`, then replies from a new GOD chat.
3. **VM review bundle to the Mac:** `send --to bot:GOD --item <n> --file` ("copied to that bot's computer") is unverified from a remote worker. If refused, UI builds go to the Mac and VM pages show only the system graph from the PR.
4. **GOD's Orca Cloud sends no `ci_passed`, `pr_conflicted`, `labeled`, `issue_closed`** (trigger-options): we lean on GitHub auto-merge and `watch-pr`'s deadline run; repos need "Allow auto-merge".
5. **His own GitHub comments start no automation**, so page decisions reach GOD by handoff, never by a comment event.
6. **GOD's router as sole coordinator:** I did not verify that bot mail is held durably across a chat restart. The router must stay code-only so Haiku never runs `advance`.
7. **Orca's cleanup "waiting N days" rule** (33 rows at 3 days, 19 at 1): an unlinked workspace may be removed. Possibly part of the 5–6 Dec losses; only the last cleanup report is readable.

**Risks:** one identity (`bot:GOD`) carries everything, so an Orca change to bots or items hits the whole factory (one seam to watch, not five). The item beside the issue stays honest only because `advance` is its single writer. Design sessions and UI builds on the Mac cost Mac capacity (4 GB disk free).

**Not verified:** the docs inside Orca.app (I read CLI help and bundled skills); whether `send --to dispatch:` reopens a settled brother-vm worker; GitHub merge queue on his plan; caller checks for deleted modules.
