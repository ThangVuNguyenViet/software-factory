# sf#901: why the PR #795 hand-back sat a day with no work (facts, 8 Dec 2026)

Gathered by the sf#901 design session from brother-vm's Orca mailbox, the worker's Pi session file, the dispatcher's logs on the Mac and git. Commands are listed so anyone can redo them.

## Timeline (UTC)

| When | What | Source |
| --- | --- | --- |
| 7 Dec 04:45 | #698's build starts on brother-vm as `ctx_48cce0916fb0` (Pi, terminal `term_9fa59f97`) | `wakeups.jsonl` kind start |
| 7 Dec 04:57 | Worker sends worker_done for PR #795 and ends its turn | brother-vm inbox, run `run_b8dc5ffe829e` |
| 7 Dec 05:56:21 | Dispatcher sends "the stack base changed"; Orca opens a follow-up dispatch `ctx_da3a588a99b5` on the same terminal | `wakeups.jsonl` kind send; `worker-show ctx_48cce0916fb0` (handedOnTo) |
| 7 Dec 05:56:24 | The worker's first model call fails: Anthropic 403 `oauth_not_allowed_for_organization` | Pi session file, last lines |
| 7 Dec 05:56:26 | Orca writes "Worker stopped without reporting" to the brother-vm run mailbox; it is never read (`read: 0`) | brother-vm inbox |
| 7 Dec 05:56:46 | The resume ("merge conflict with main") is delivered; the model call fails again: `multiprovider: provider "anthropic" has no account available until 06:01:24` | brother-vm inbox; Pi session file |
| 7 Dec 05:56:46 | Last write to the worker's Pi session file. The worker never takes another turn | `ls -la` of the session file |
| 8 Dec 03:21 to 09:17 (at least) | The dispatcher holds #698 each tick: "brother-vm does not answer" | `loop.log`; `~/.orca/bots/god/unreachable/brother-vm` |
| 8 Dec 05:38 | GOD's ad hoc drift worker on the Mac (`viperfish` worktree, the owner's drift decisions) rebases PR #795 and writes `339104e` (05:45), pushed 05:58 | Mac Pi session `2026-12-08T05-38-09`; PR #795 commits |
| 8 Dec 09:56 | The dispatcher reads the new head: build -> verify -> merge-gate -> merged | #698 state comments |
| 8 Dec 09:57 | Orca closes `ctx_da3a588a99b5` as failed: "Worker exited without reporting" | brother-vm inbox |

## Findings

1. **The resumed worker never ran.** Both messages of the hand-back reached it within 25 seconds and both model calls were refused by Anthropic (an account refusal, then the multiprovider cooldown that followed). Pi ended the turn on the error and nothing woke it again. The issue's "first new commit 8 Dec 05:44" was not this worker: it was GOD's ad hoc drift worker on the Mac.
2. **The stop report went to a mailbox nobody reads.** Orca wrote "Worker stopped without reporting" into brother-vm's run mailbox. The dispatcher reads mail with `orca orchestration check` on the Mac only (`dispatcher/askrelay.py` `read_mail`), so it never saw the stop.
3. **The dispatcher could not look either.** For much of the gap it held #698 as "brother-vm does not answer" (the Mac's Orca environment link to brother-vm failed: `websocket: bad handshake` in `wakeups.jsonl` page-keep rows), so no worker-show or screen read ran.
4. **The same refusal is already decided.** ADR 0043 (sf#881, in build) resumes a refused worker every 15 minutes and puts one line per machine on the owner's waiting list after 30 minutes. Had it been in place and able to reach brother-vm, the worker would have resumed at about 06:11.
5. **Where the fix belongs now.** ADR 0046 (owner, 8 Dec 2026) replaces resume with a lease: one machine, and "a lost worker is a new worker on the same branch". A hand-back that makes no progress is a lost worker; the lease's expiry is the nudge-then-fresh rule this issue asked for. A separate watchdog module in today's tick would be one more keeper that ADR 0046 deletes.

## Commands

```sh
ssh brother-vm 'orca orchestration worker-show --dispatch ctx_48cce0916fb0 --json'
ssh brother-vm 'orca orchestration inbox --run run_b8dc5ffe829e --json --full --limit 400'
ssh brother-vm 'tail -n 8 ~/.pi/agent/sessions/--home-azuraith-Workspace-software-factory-worktrees-software-factory-software-factory-698-build--/*.jsonl'
grep 698 ~/.orca/bots/god/state/wakeups.jsonl
gh api repos/ThangVuNguyenViet/software-factory/pulls/795/commits --jq '.[]|[.sha[0:7],.commit.author.date,.commit.committer.date]|@tsv'
grep -rl 'pi-subagents, so main' ~/.pi/agent/sessions
```
