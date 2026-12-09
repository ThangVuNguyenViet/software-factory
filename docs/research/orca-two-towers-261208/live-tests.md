# Live tests of the two towers' bets (8 Dec 2026)

Worker task_eb5560c1b6af, Orca 1.4.290 on the Mac (brother-vm runs orca-server 1.4.279). Raw outputs are in `~/tmp/two-towers/` (`t1/` … `t7`), named below.

**Stand-in bot.** `orca bot create` needs the owner: it only "proposes a new bot to your owner as a card … created only when they accept". I did not use GOD either. GOD's router extension sends every mail in every GOD chat to the live dispatcher (`bin/dispatch event`), so test mail there would have reached running factory tasks. I used **Retro** instead. Retro is a second pi bot on this Mac that has been idle for 4 days, has no factory wiring and has no GitHub connector. I drove it through two new side chats (chat A `27649da5…`, chat B `26b9a283…`), never its Home chat. Each test step was a script that a Retro chat ran with its own shell. That makes the caller a real bot chat, with the chat's own `ORCA_AGENT_SESSION_ID` and bot token.

**Test repo.** `ThangVuNguyenViet/sf-matt-smoke`, cloned as an Orca project into `~/tmp/two-towers/` on the Mac and into `/home/azuraith/tmp/two-towers/` on brother-vm. Both have since been removed (see Cleanup).

## Summary

| # | Bet | Result | Tower A | Tower B |
|---|---|---|---|---|
| 1 | Coordinator without `run-use` | **PASS** (with one hazard) | holds | holds |
| 2 | A launchd process hands off to a bot | **PASS** (needs `--from bot:<name>`) | holds | holds |
| 3 | Remote worker linked to an item; send and reopen | **PASS** (my-pc; brother-vm had no working model) | holds | holds |
| 4 | A file from a remote worker reaches the Mac bot | **FAIL** | breaks | breaks |
| 5 | A second bot's Needs-you item next to GOD's | **PARTIAL** | per-bot lists | fine (GOD only) |
| 6 | Workspace cleanup keeps open-item and unpushed workspaces | **PASS** (Mac); brother-vm has no rules | holds | holds |
| 7 | Auto-merge, required checks, `watch-pr` | **FAIL** | breaks | breaks |
| 8 | brother-vm over Tailscale; my-pc projects | **PARTIAL** (possible, needs one owner login) | holds | holds |

## 1. Coordinator without `run-use`: PASS

**Run.** Chat A ran `t1/chatA.sh`: one `bot item add`, then three `worker-start --spec-file spec.md --worktree new-top-level --repo id:5ab07f2f… --agent pi --model anthropic/claude-haiku-5-5 --item 355`. It made no `run-use` and no `run-create` call.

```
== run-current before
runId=none
== worker-start w1 … exit 0  dispatchId ctx_e918a7fed1a5 runId run_8f8231757204 linkedItem 355
== worker-start w2 … exit 0  dispatchId ctx_e3d9038cd917 runId run_8f8231757204
== worker-start w3 … exit 0  dispatchId ctx_ac560a96e7bc runId run_8f8231757204
== run-current after
runId=run_8f8231757204 objective=tt1-w1
item 355 · In progress … dispatch:ctx_e918a7fed1a5 · working / ctx_e3d9038cd917 · working / ctx_ac560a96e7bc · working
```

The first `--spec` start created a Run and bound it to the chat. The next two starts joined that Run.

**Sends to the three dispatches.** Each worker logged every message it got to `t1/recv.log`.

| Caller | Command | Result |
|---|---|---|
| Chat B, same bot (`t1/chatB.sh`) | `send --to dispatch:<each of 3>` | 3× `ok`; all 3 logged it |
| Chat B | `send --to run:run_8f8231757204 --type dispatch` | refused: `A bot takes --type question … handoff … or status`. `run:<id>` addresses the Run's coordinator, which is the bot, not the workers |
| `nohup`, `env -i`, cwd `~` (`t1/ext.sh`) | no `--from` | `selector_ambiguous` ("This command needs your own caller identity") |
| launchd-like, `env -i`, cwd `/` (`t1/ext2.out`) | no `--from` | `no_active_sender_terminal`: "Pass --from with your own terminal's handle" |
| `nohup`, `env -i` | `--from bot:Retro` (with or without `--run`) | `ok`; delivered from `bot:Retro` |
| `nohup`, `env -i` | `--from bot:GOD` to Retro's worker | `ok`; delivered from `bot:GOD` |
| Unrelated worker session (me, another Run) | `send --to dispatch:ctx_ac560a96e7bc` | `ok`; delivered |

None of these returned `consumer_fenced`, `stable_pane_required` or `run_not_found`.

**What `run-use` does** (`t1/chatB2.sh`, then `t1/chatA6.sh`):

```
chat B: run-use --id run_8f8231757204 -> runId=run_8f8231757204   (chat B is now the Run's coordinator)
chat A: run-current                   -> runId=none                (chat A lost it, with no error)
chat A: send --to dispatch:ctx_ac56…  -> ok (delivered)
chat A: worker-start --item 355       -> ok, runId=run_e65f0c191136, runCreated:true   (a NEW Run)
chat A: worker-stop ctx_ac560a96e7bc  -> ok, stopped
```

**The rule, as observed:**

- **Sending** to `dispatch:<id>` is open to any caller Orca can identify. That covers any chat, any bot, any other worker, and a plain process that passes `--from bot:<any bot on this Mac>`. Orca does not check that the sender is the coordinator or owns the item. A caller with no identity (no Orca env and no `--from`) is refused with `no_active_sender_terminal`, or with `selector_ambiguous` when its cwd matches more than one Orca workspace. `worker-stop --dispatch` also worked from a chat that was no longer bound to the Run.
- **Coordinating a Run** (its mail, escalations and automatic continuation) belongs to one chat: the one that started the Run, or the last one to call `run-use`. `run-use` from another chat of the same bot moves the Run without telling anyone. The first chat's next `worker-start` then quietly opens a second Run, so the task's workers end up split over two Runs with different coordinators. In this short test that showed up as no error at all. It is the path to the fenced and lost-Run errors seen on 6–8 Dec, once the ex-coordinator tries Run-scoped actions.
- **Automatic continuation is Run-scoped.** When I (not the coordinator) reopened a settled worker, chat A got this escalation: "Orca could not continue the worker … worker-start needs the coordinator bound to the Run, or a worker on an active Dispatch in it." The mail itself is kept for the next send.
- **Each time a chat worker ends a turn without `worker_done`**, its coordinator gets a HIGH escalation, "Worker stopped without reporting". Four came in a few minutes from three idle test workers. A worker that waits on a page click must not end its turn idle without reporting, or the coordinator gets woken over and over.

**For the towers.** Both stand: one chat starts and coordinates, and no one calls `run-use`. Tower A's "all of Factory's turns run in one chat" is required, not optional. Any second chat or process of the same bot may send to dispatches, but must never start workers or call `run-use`. The same applies to Tower B's "GOD's router is the only coordinator", and GOD has 31 chats today. A page server can send with `--from bot:<bot>`, and that is enough.

## 2. A launchd process hands off to a bot: PASS

**Run.** A real launchd job (`t2/com.twotowers.t2.plist`, bootstrapped into `gui/501`, cwd `/`, no `ORCA_*` env) ran `t2/send.sh`. Output is in `t2/launchd-run1.out` and `t2/launchd.out`.

```
ORCA vars: 0
handoff, no --from            -> no_active_sender_terminal (exit 1)
handoff --from bot:Retro --to bot:Retro --item 355  -> ok msg_2ad053e488fd
handoff --from bot:GOD   --to bot:Retro --item 355  -> ok msg_54b0c9ea253a
```

**Arrival.** `orca bot chats --bot Retro` showed that chat A, the chat that owns item 355, received the handoff. It was not the Home chat. Its last message read: `From: BOT:GOD (bot:GOD) (handoff) Subject: two-towers test 2: launchd handoff (--from bot:GOD)`. Retro could not reply to it: `terminal_not_found: Terminal bot:GOD has no live pane or durable Run/Dispatch mailbox`. A handoff from a process has no mailbox for replies.

**For the towers.** The page server can stay under launchd. Tower A's fallback (a kept-open terminal) is not needed. It must pass `--from bot:<bot>`, use `--item <n>` so the mail reaches the chat that owns the item, and expect no reply. `--from` is not authenticated between bots on one Mac, so any local process can speak as any bot. That is fine for one owner on one Mac, but worth knowing.

## 3. Remote worker, item link, send and reopen: PASS

**Start and link** (`t3/chatA2.out`, `t3/chatA5.out`):

```
worker-start --on brother-vm … --item 356
  -> invalid_argument: "--item can't be combined with --on: worker-start --item starts workers on this computer, where the item is."
worker-start --on brother-vm --worktree new-top-level --repo id:058e02df… -> ok ctx_9c1b7d051774 (runId stays run_8f8231757204 on the Mac)
bot item link 356 dispatch:ctx_9c1b7d051774 -> ok; link { host: "brother-vm", state: "working" }
```

**brother-vm could not run a model.** The Mac sent it a `dispatch:` message ("retry …"), and that message arrived ("From: PEER:PEERCONV…"). But every turn failed with `provider "anthropic" has no account available`. A direct check found `claude-code/…` returned 429 and `openai` returned `invalid_grant`, so the VM has no working model account right now. I stopped that worker and repeated the test on **my-pc**:

```
worker-start --on my-pc --worktree 'id:080a857a…::\\wsl.localhost\Ubuntu-24.04\home\thang\Workspace' --agent pi -> ok ctx_6540ce817883 (mode: terminal)
bot item link 356 dispatch:ctx_6540ce817883 -> item 356: "tt3-remote-pc · working on my-pc"
```

**Does the item count it as running?** Yes. Orca's own nudge code (in `app.asar`) fires only when `status == working` and no link is a dispatch in a running state (or an active automation). Remote links carry `state: working` like local ones. Chat A's transcript has exactly two nudges for item 356:

```
15:29:49Z [Orca: Item 356 is In progress but nothing is running for it …]   <- after the brother-vm worker was stopped
15:32:49Z [Orca: Item 356 is In progress but nothing is running for it …]   <- the moment the my-pc worker sent worker_done
```

No nudge came while a linked remote worker was working (15:27 to 15:29 and 15:30 to 15:32).

**Send and reopen after it settled.** The worker had sent `worker_done`, and its state was `succeeded`.

```
send --to dispatch:ctx_6540ce817883 --subject "PING 2 …" -> {"delivery":"follow_up","followUpOf":"ctx_6540ce817883","dispatchId":"ctx_dc1712254cd0", same terminal, state ready}
```

The worker ran again and sent a second `worker_done`. The follow-up dispatch is a new `ctx_` id, and it is not linked to the item unless the sender passes `--item` from the bot's chat.

**For the towers.** Both hold: `--on`, then `item link`, then `send --to dispatch:`. After each reopen, the bot has to link the new follow-up `ctx_` (or send with `--item <n>`), or the item will nudge. Placement must check that the target machine can run a model, not just that it is reachable. brother-vm answered on every call while it had no working model at all.

## 4. Files from a remote worker: FAIL

**Run** (`t3/remote-pc-worker-done.txt`, `t3/remote-pc-onclient.txt`). The my-pc worker built a 2,000,110-byte self-contained HTML file, sha256 `a4f16f59…dd85`.

```
orca-ide orchestration send --to bot:Retro --item 356 --type handoff --file review-2mb.html
  -> runtime_error: "There is no bot named Retro and no other bot on this computer"
orca-ide bot list (on my-pc)
  -> "MacBook Pro" (paired computer, connected): --on-client 88ae25f3-…  No bots listed …
     "that computer's owner hasn't let agents here message its bots. Its owner turns it on in Settings → Bots → Messages from other computers"
send --on-client 88ae25f3… --to bot:cf3a0706… --item 356 --file …
  -> invalid_argument: "--on-client carries a subject and body; --chat, --item and payload fields name work on this Orca only."
send --on-client 88ae25f3… --to bot:cf3a0706… --file …   (no --item)
  -> ok, warnings: ["MacBook Pro can't receive files from this Orca, so the message went without them."]
```

**Result.** The file did not reach the Mac. A worker on a server resolves `bot:<name>` on that server's own Orca. The cross-computer path (`--on-client`) cannot carry `--item` and drops files. The message without the file did not reach Retro's Home chat either, because the Mac setting "Messages from other computers" is off. The worker's own Mac-side mail (`worker_done`) does reach the coordinator, but as text only.

**For the towers.** Tower A's "files reach the Mac by `send --file` (Orca copies it to the Mac)" and Tower B's VM review bundle both fail. What works today:

- (a) Build review pages on the Mac. Tower B's fallback already says UI builds go to the Mac.
- (b) Have the Mac pull the file: Factory or the page server copies it with `scp` or `rsync` from the remote path that the worker names in `worker_done`.
- (c) Push the page to the PR branch or a gist. This breaks the "never on GitHub" rule.

(a) plus (b) is the smallest.

## 5. Needs you across bots: PARTIAL

**Run.** Chat A set Retro's item 355 to `--status needs-you --ask …` (`t5/chatA3.out`), with GOD already holding items in Needs you. I then read Orca's window through `orca computer get-app-state`, which reads the accessibility tree and takes a screenshot without bringing the window forward. The screenshot is `t5/needs-you-sidebar.png`.

```
button (expanded) Collapse Bots, 2 bots, 2 need you, 2 unread, 1 working
  Retro   — text "1 needs you"   (Home Chat, test chat A, test chat B)
  GOD     — text "4 need you"    (Home Chat, workers …)
```

**What it shows.** Both bots appear in the same Bots panel. Each bot row carries its own count, and the panel header adds the bots up ("2 need you" = 2 bots waiting on him). I did not find one merged list of every bot's Needs-you items. Each bot's waiting items sit under that bot. I did not click into other views, so I could not confirm whether one exists elsewhere in the app; I left the owner's window untouched.

**For the towers.** Tower A's Factory items would show under "Factory · N need you", next to GOD, not inside GOD's list. If the owner wants one list, Tower A's own fallback, writing Factory's items `--for bot:GOD`, needs a test. Tower B, where only GOD writes items, avoids the question.

## 6. Workspace cleanup: PASS on the Mac; brother-vm has no rules

**Mac.** The output of `orca workspace cleanup report` is shown in excerpt in the log; the full preview is in `t6-preview-mac.json`.

```
Next run: hourly. Last run: Removed 1, kept 104.
  god-finish-2   kept  bot work still active (no changes)
  critic-201-c8890c0 kept uncommitted changes (released orchestration worker)
  paino-207-build kept  waiting 0 of 3 days
  software-factory-895-build kept waiting 0 of 1 days
```

The owner's policy, from Orca's settings store (`profile-state.db`, `settings.workspaceCleanupPolicy`):

```
{"botWorkspaces":{"enabled":true},"merged":{"enabled":true},"unchanged":{"enabled":true,"afterDays":1},
 "inactive":{"enabled":true,"afterDays":3,"action":"delete"},"automationRuns":{"enabled":true},
 "orchestrationWorkers":{"enabled":true},"keepWhen":"uncommitted"}
```

The keep rules, from Orca's cleanup code in `app.asar` (blocker table `i6`):

- **Not removable:** `main-worktree`, `folder-repo`.
- **Kept whatever the rule says:** `active-workspace`, `live-agent`, `bot-work-active`, `bot-workspace-shared`, `open-pr`, `running-terminal`, `dirty-editor-buffer`, `dirty-files` (uncommitted), `unpushed-commits`.
- **Ignored files** keep a workspace only with `keepWhen: any-local-files` or for a bot workspace.
- **`bot-work-active`** means the workspace's dispatch, its branch's PR, or its automation is held by an open bot item. Orca checks this again right before it removes anything.

**Answers.**

- **Open item:** kept.
- **Unpushed commits:** kept.
- **Removing an unlinked workspace after N days:** yes. `unchanged` removes a workspace with no changes after **1 day**. `inactive` deletes one with no activity after **3 days**, unless one of the blockers above applies. Tower B's risk 7 is real. An unlinked workspace that holds only pushed commits and no open PR is deleted after 3 days.

**brother-vm.** `cleanup report --environment brother-vm` returned "No cleanup rule is on for any project here, so no run is scheduled. No cleanup runs yet." Nothing is removed there, so workspaces pile up. Separately, the VM shows about 150 live `orca_pty_…` scopes under its daemon. I did not investigate that.

**For the towers.** Both hold on the Mac: link every worker and keep its item open until the work is merged. For remote workspaces, the VM's rules are off and the VM's Orca does not hold the Mac's items. So Tower B's `release(task)` should run `orca worktree rm --environment <server>` when the task closes. Otherwise the cleanup rules have to be turned on per server, and then they cannot see Mac items.

## 7. GitHub side: FAIL

**Repo settings** (`t7-github.tsv`; read only, nothing changed):

| Repo | Private | Allow auto-merge | Required checks / branch protection | Orca GitHub app |
|---|---|---|---|---|
| ThangVuNguyenViet/software-factory | yes | **off** | **unavailable**: 403 "Upgrade to GitHub Pro or make this repository public" | not readable with the gh token; see below |
| ThangVuNguyenViet/baron | yes | **off** | **unavailable** (403, same) | not readable; see below |
| Braise-Lab/carehub | yes | **off** | **unavailable** (403, same) | `orca-bots` installed, all repos |
| Braise-Lab/kfc | yes | **off** | **unavailable** | `orca-bots`, all repos |
| Braise-Lab/recsys | yes | **off** | **unavailable** | `orca-bots`, all repos |
| Braise-Lab/paino | yes | **off** | **unavailable** | `orca-bots`, all repos |
| Braise-Lab/nestle-vn (branch `master`) | yes | **off** | **unavailable** | `orca-bots`, all repos |
| Braise-Lab/braise-ai | yes | **off** | **unavailable** | `orca-bots`, all repos |

`gh api orgs/Braise-Lab --jq .plan.name` and `gh api user --jq .plan.name` both return `free`.

On GitHub Free, private repos get neither branch protection nor rulesets, which means no required checks. Auto-merge on private repos also needs Pro or Team. "Allow auto-merge" is off everywhere, and turning it on would not help without required checks. **GitHub cannot be the merge gate on the current plans.**

**Is `watch-pr` usable?** No, on any repo.

```
orca automations watch-pr ThangVuNguyenViet/sf-matt-smoke#7 --bot GOD … -> runtime_error: "This computer's Orca Cloud doesn't send that GitHub event (or label=) yet"
orca automations watch-pr Braise-Lab/carehub#1327 --bot GOD …         -> same error
orca automations watch-pr … --bot Retro                               -> "Retro has no GitHub connector"
```

`watch-pr` waits on `ci_passed`, `pr_conflicted` and `pr_closed`. `trigger-options` says GOD's Orca Cloud does not send those yet, so the command is refused before it creates anything.

The workaround Orca accepts is `orca automations create --bot GOD --once --by … --on "github.pr_merged subject=<o/r#n>"`, which succeeded (`t7-once.json`). Live check: I merged sf-matt-smoke#7 at 15:34:11Z with that wait armed. It had **not fired 12 minutes later** (polled until 15:46:35Z; `automations list` still showed it, and it had no run). I removed it. So for the personal account, either the Orca GitHub app is not installed on ThangVuNguyenViet repos, or pr_merged events do not arrive. I could not tell which: `gh api user/installations` needs an app token. Braise-Lab has `orca-bots` installed on all repos (`gh api orgs/Braise-Lab/installations`), but I did not merge anything there to test an event.

**For the towers.** Both towers lean on "GitHub auto-merge waits for required checks" and on `watch-pr`, so both need a change.

1. Either the owner upgrades (GitHub Pro for the personal repos, Team for Braise-Lab), or the factory keeps a small merge step of its own: check the head SHA and that CI is green (`gh pr checks`), then `gh pr merge --match-head-commit`. Tower B already keeps about 120 lines here, so it is closer.
2. Replace `watch-pr` with `automations create --once --on "github.pr_merged subject=…"` plus `--on "github.ci_failed subject=…"`. Only ci_failed, pr_merged, review, review_comment and comment are sent today.
3. Factory, a new bot in Tower A, needs its own GitHub connector. Retro shows that a bot without one cannot wait on GitHub events at all.

## 8. Machines: PARTIAL (possible, not free)

**brother-vm.** The Mac pairs with it through an ssh tunnel (`~/Library/Application Support/orca/orca-environments.json`: `ws://127.0.0.1:16768`; `ssh -NT -L 127.0.0.1:16768:127.0.0.1:6768 brother-vm`, pid 26004). On the VM:

```
orcad-server.js --bind 127.0.0.1 --port 6768 --pairing-address 127.0.0.1:16768 --refuse-public   (systemd user unit orca-worker-runtime.service)
tailscale: installed (/usr/bin/tailscale) but "Logged out. Log in at: https://login.tailscale.com/a/…"
ip: 192.168.1.5 on the brother's LAN only
Mac tailnet: macbook-pro 100.122.38.107, admin (my-pc) 100.69.106.71 — no brother-vm
```

Pairing over Tailscale is possible. `orca serve` takes a Tailscale `--bind` and `--pairing-address`, and accepts 100.64/10 clients without `--allow-public`. It needs three steps:

1. A one-time `sudo tailscale up` on the VM, signed in to the owner's tailnet. That is his login, or an auth key he creates.
2. A change to the unit's flags: `--bind <vm-ts-ip>` (or 0.0.0.0) and `--pairing-address <vm-ts-ip>:6768`.
3. Swap the Mac's endpoint to `ws://<vm-ts-ip>:6768`, as was done for my-pc today (`orca-environments.json.bak-20261208-tailscale` shows `192.168.1.11` changed to `100.69.106.71`), or re-pair.

Step 1 needs the owner once. I made no changes.

**my-pc and `setup-clone`.** my-pc is paired over Tailscale (`ws://100.69.106.71:6768`). It has only two folder projects: `C:\Users\Admin` and `\\wsl.localhost\Ubuntu-24.04\home\thang\Workspace`. All 8 repos are already cloned in WSL, at `/home/thang/Workspace/{baron,braise-ai,carehub,kfc,nestle-vn,paino,recsys,software-factory}`, on `main` (`master` for nestle-vn), and `git ls-remote` works. So **`setup-clone` is not needed**. Each repo needs one setup-existing-folder command:

```
orca project setup-existing-folder --environment my-pc --host local --kind git \
  --project github:<owner>/<repo> --path '\\wsl.localhost\Ubuntu-24.04\home\thang\Workspace\<repo>'
```

`setup-clone` would also work, with the same `--project` and `--host local` and `--destination '\\wsl.localhost\Ubuntu-24.04\home\thang\Workspace'`. But it would clash with the existing folders. Three other facts about my-pc:

- Workers there start in `mode: terminal`, not structured chat ("the execution host cannot create one here").
- Plain `orca` is not on the WSL PATH; only `orca-ide` is (`/mnt/c/Users/Admin/AppData/Roaming/orca/wsl-managed-cli/…/orca-ide`). Briefs that run `orca …` on my-pc must say `orca-ide`, or the PATH has to be fixed.
- `pi -p` over ssh fails with `node: No such file or directory`. Orca's own launch works.

**For the towers.** Both say "pair brother-vm over Tailscale", which needs one owner step. Both place builds on my-pc, which needs 8 commands and the `orca-ide` fact in briefs. Both pick "the first ready server". That check has to include a working model account (see test 3).

## Cleanup

- Workers: all stopped or settled and released: ctx_e918a7fed1a5, ctx_e3d9038cd917, ctx_ac560a96e7bc, ctx_8117c6cfb6be, ctx_9c1b7d051774, ctx_6c6c0f1f3c10, ctx_6540ce817883, ctx_dc1712254cd0. Their Runs, run_8f8231757204 and run_e65f0c191136, have no live workers.
- Items: Retro 355 and 356 cancelled ("throwaway test, over").
- Workspaces: tt1-w1..w3 removed on the Mac, and tt3-remote and tt3-remote-b on brother-vm (`worktree rm --force --delete-branch`). The project setups for sf-matt-smoke were deleted on both machines, and the clones removed. The `~/tmp/two-towers` test files were removed on brother-vm and my-pc.
- GitHub: sf-matt-smoke PR #7 merged, then `tt7.txt` removed on main (067496d). No other branches were created, and nothing was changed in the dispatcher.yaml repos.
- launchd job `com.twotowers.t2` booted out; its plist was only ever in `~/tmp/two-towers/t2/`. The GOD automation d518c13e was removed. The two refused `watch-pr` calls created nothing.
- Left behind: two Retro side chats ("Two-towers test chat A/B"). I found no command to delete a chat. Also, one stray message "group from unrelated worker" went to my coordinator's worker ctx_d570c29c346c by a mistaken `@all`, followed by a one-line "ignore it".
- Not touched: GOD's Home chat, factory tasks, the ssh tunnel, Orca settings, repo settings.

## What this means overall

- **Both towers' core holds.** One bot chat coordinates; `send --to dispatch:` reaches workers from anywhere, including a launchd page server using `--from bot:<bot>`; remote workers link to items and count as running; a send reopens a settled worker; Orca's Mac cleanup keeps linked and unpushed work.
- **Two bets fail, and both towers made them.**
  - Files from remote workers do not reach the Mac. Build review pages on the Mac, or have the Mac pull them.
  - GitHub can be neither the merge gate nor the PR waiter. Private repos on Free have no required checks or auto-merge, and `watch-pr` is refused by this Orca Cloud. Keep a small merge step and use `--once --on github.pr_merged / ci_failed` waits.
- **Tower B fits slightly better as tested.** It writes all items from GOD, which avoids the per-bot Needs-you split. It keeps a merge step. It already plans the Mac-only fallback for UI builds. Tower A's separate Factory identity is the cleaner answer to test 1's hazard, but it needs its own GitHub connector, and its items show under their own bot.
