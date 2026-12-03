# Trust boundary of the GOD gate pack

> **Advisory since 2026-12-03.** The "Rules the code enforces" below are checked and reported as `ADVISORY (not blocked)`; none of them refuses a command any more (see `god/README.md` for what still stops one). The list describes what the gates did before, and what a switch back on restores.

## Two halves

| Half | Where it is installed | What it does | Who may run it |
|---|---|---|---|
| Skill (`skill/god-review-gates`) | A shared skill folder, e.g. `~/.orca/bots/god/skills/god-review-gates` | `spec.mjs`, `assemble.mjs`, `check.mjs`, `blocked.mjs`, `report.mjs`. Read the gate state; write only their own `--out` files | GOD, any worker, the owner |
| Privileged (`privileged/`) | A root outside every skill folder, e.g. `~/.orca/bots/god/gates/{bin,lib,templates}`, copied read-only by `install.sh` | `queue.mjs` (launch gate, round counter writes, blockers), `review-gate.mjs` (the approval and findings writer, implementor record, abandon), `item-needs-you.mjs` (the PR card gate), `spawn-gate.sh` | GOD only |
| Gate state | `GOD_STATE_DIR`, else `stateDir` in `~/.config/god-gates/config.json`, else `~/Library/Application Support/god-gates/state` | `rounds.json`, `approvals/`, `findings/`, `worker-queue*.json`, `blockers.json`, `spawn-log.json`, `worker-telemetry.jsonl` | written only by the privileged half |

Rules the code enforces:

- The privileged commands refuse a state directory inside a skill folder (`/skills/`, `/.agents/`, `/.claude/`, `/god-review-gates/`), and `install.sh` refuses a state or privileged root there.
- `install.sh` copies the privileged code and its own `lib/` and `templates/` (`cp -RL`, never a link), so editing a skill checkout cannot change what the approval writer runs, and marks them read-only.
- The skill scripts open the state read-only. `assemble.mjs` writes its downscaled images next to the artifact, never into `approvals/`.
- `assemble`, `check` and the card gate refuse an approval that is not inside `<state>/approvals`, is not v2, or is not the approval the round counter recorded for the PR's last counted round.

## What a worker can and cannot do

A worker can read the skill, read the state, run the skill scripts, and build specs and artifacts. It is told never to run the privileged commands or edit the state, and none of its briefs name them.

It is **not** stopped by the operating system. GOD and its workers run as the same macOS user, so a worker that ignores its brief can `chmod u+w` the privileged copy or write `rounds.json` by hand. The pack is wrapper-enforced against mistakes, not against a hostile worker. The checks that make a forged state costly today:

- An approval names the reviewer dispatch, and `verify` checked it against Orca's launch record and the Pi session's model; a hand-written approval skips that, but `check` still refuses one the round counter does not point to.
- Evidence is copied and hashed; artifacts carry the approval's manifest hash; the live PR head and base are read from GitHub at every step.

## Closing the gap (not built; owner decision)

1. Run the privileged half as a separate macOS user or a `launchd` daemon that owns the state directory (mode 0700). GOD calls it over a local socket; workers have no route to it.
2. Sign approvals with a key only that daemon holds; `check` verifies the signature.
3. Ask Orca for a per-bot deny-list so GOD itself cannot call `orchestration worker-start`, `bot item set --status needs-you` or `bot item comment --file` directly; until then those calls bypass every gate (see GOD's `docs/enforcement.md`).

Until 1 is done, describe the gates as "wrapper-enforced", never as "enforced against workers".
