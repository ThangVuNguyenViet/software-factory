# 0033: Owner page clicks are handled by the page server's hook and by the tick; no listener process

Date: 2026-12-07. Status: accepted. Owner (grill of #717, 7 Dec 2026): "agree all: the page server handles each click itself, the tick is the backstop for any saved but unhandled click, worker replies move to the tick, the page shows Saved then Handled instead of listening, same for ask pages, zombie fix stays". Amends ADR 0021 (how the review page's answer reaches the dispatcher).

## Context

Each review page had its own listener process (`dispatch review-serve`), and the ask server ran its own 1-second pump thread for the one-question pages. Each listener wrote a `listener.json` heartbeat. On 6 Dec 2026 the listeners for software-factory#662 (PR #669), #649 (PR #670) and carehub#1157 died as zombies of the loop. The loop `execv`s on new code, so `Popen` never reaps its children. `os.kill(pid, 0)` still reported them alive, so `ensure()` never restarted them. The owner's Merge clicks sat in `events.jsonl` for hours with nothing handling them.

## Decision

1. **The page server handles each click.** The dispatcher writes `<session>/on-send.json` (`{"argv": [... "page-event", <session>]}`) and `<session>/dispatch.json` (what the page is for) when it serves a review or ask page. grill-with-ui's server runs that argv on every saved Send, one run at a time. It also runs it once at start when Sends were saved while it was down. `dispatch page-event` handles every Send past `agent.handled` under a per-session `flock`.
2. **The tick is the backstop.** Before it reads the tasks, every tick handles any saved, unhandled Send on the review pages it serves and on the open asks. If the lock is held, it skips the session. A crashed server or a failed hook therefore delays a click by at most one tick and never loses it. A second click after the answer is marked handled and changes nothing.
3. **Worker replies move to the tick.** A VM worker's `review-reply` reaches the Mac's page from the issue on the next tick. A reply made on the Mac shows at once.
4. **The page shows facts.** With `on-send.json` the page shows "Saved #n", then "Handled #n", then "Handled: <note>" when the decision is carried out. It never says "listening". When the server is down the page does not load.
5. **Servers are stopped by the tick.** A page answered in the last 5 minutes keeps its server, so the owner can read "Handled". After that, and for any page no task waits on, the tick stops the server. It first confirms the pid is still the server for that session, so a reused pid is never killed.
6. `dispatcher/proc.alive` treats a zombie as dead (the coordinator's fix, kept). Page and ask servers still need it.

## Consequences

- No listener process, heartbeat file or restart logic in the dispatcher. `dispatch review-serve` is gone.
- Before grill-with-ui has the hook, the tick still handles every click, a minute later.
- Info files written before this change name their listener. The first `ensure` stops that listener and serves the same session again with the hook.
