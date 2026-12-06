---
status: accepted
date: 2026-12-05
decided-by: owner (5 Dec 2026, through the coordinator)
supersedes: ADR 0019 for the build part ("the same thread builds")
---

# A design session, then one implementor per ticket

A task has two sessions of its own, one after the other:

1. **Design session** (roles `grill` and `prototype`). It grills, researches, prototypes, approves the spec and, for big work, runs `/to-tickets`. It files the approved issue, or each ticket, with a state comment: the spec, the design doc link and the owner's decisions in his words (ADR 0023). Amended by ADR 0026 (owner, 6 Dec 2026): it then stays open while the idea evolves, files later approvals as new tickets that arrive already approved, and ends only when the owner closes it or every ticket it filed is merged or closed. No restart for size; its cost shows in `dispatch stats`.
2. **Implementor** (role `build`). Exactly one per ticket, started fresh at the build step. Its brief comes only from the issue: the spec, the design doc link, the state comments and, later, the PR. Every later message for the ticket goes to this implementor, resumed warm or cold: fixes, Send backs, CI failures, folded scope and verify. A new implementor starts only when Orca says the old one is gone; it is briefed from the ledger (ADR 0023) and takes the old one's place.

Two more pieces belong to the implementor:

- **Critic.** The pi-subagents `reviewer`, a fresh child of the implementor on the frozen head: one optional round, decided by `bin/critic-decide` and its floor (`dispatcher.yaml` `critic:`).
- **Review page.** Built by the implementor; the merge gate opens it.

The issue's state comments name both sessions (a `Sessions:` line written by `bin/dispatch state`), and the review page's Open in Orca switches to the implementor, so the owner's deep dive into either session is one click.

## Models

| Session | Kind | Model |
| --- | --- | --- |
| Design session | Orca worker (dispatcher) | Opus 5.5, medium effort |
| Implementor | Orca worker (dispatcher) | Opus 5.5, medium effort (owner: one-shot builds, so the fresh reviewer stays optional) |
| Retro (ADR 0025) | Orca worker (dispatcher) | Sonnet 5.5, medium effort |
| Research and scouting (owner, 6 Dec 2026) | Antigravity Orca workers the design session starts on the Mac (agy is there only), `dispatcher.yaml` `roles.research` | Gemini 4 Hydrogen high; the pi-subagents researcher on Sonnet when agy fails (`dispatch doctor` says so) |
| reviewer (the optional critic) | pi-subagents builtin agent, child of the implementor, on the frozen head | Opus 5.5 |

`dispatcher.yaml` `worker:` sets Opus for every Orca worker, `roles.retro` sets Sonnet and `roles.research` sets the Antigravity agent, model and machine the design brief names. The critic is the pi-subagents `reviewer`, not an Orca worker and not a role system of our own; its model is pinned in `~/.pi/agent/settings.json` `subagents.agentOverrides`, kept the same on every machine by `bin/sf-install` (`dispatcher/install.py` `SUBAGENT_OVERRIDES`).

## In code

- `ledger.Task.design` is the first worker with a design role; `Task.implementor` is the worker with role `build`; `Task.primary` (where messages go) is the implementor once the build started, otherwise the design session.
- `steps.next_action`: design steps resume the design session (start one if there is none); the build step and every later worker step resume the implementor, and start one only when there is none.
- `workers.choose`: the design session and the implementor are resumed warm or cold, and replaced only when Orca reports them gone (`ledger.promote` keeps the replaced one's place).
- `tests/test_dispatch_sessions_per_task.py` counts sessions per task: at most one design session and one implementor, across a Send back, a CI failure and a fold.

## Why

ADR 0019 kept one thread from the grill to the merge. The design context then filled the build session, and an owner's deep dive into "the build" landed in a long grill transcript. A fresh implementor briefed only from the issue proves the issue carries everything (ADR 0023), keeps the build's context small, and still gives the owner one session per phase to open.

**Rejected:** a fresh session per step (ADR 0014's world, several sessions per task); one thread for the whole task (ADR 0019's build part).
