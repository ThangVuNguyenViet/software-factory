---
status: accepted
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 1, revised the same day)
---

# Keep warm workers: rebind the worker's Run before resuming it

Round 1 accepted "a fresh session from the ledger and the branch". The owner then asked whether `consumer_fenced` comes from switching GOD chats: "if so, I still want to keep my warm worker to save token cost" (4 Dec 2026). So warm-worker reuse stays.

What the fence is: an Orca coordinator is bound to one Run at a time. `worker-start --spec` with no bound Run creates a new one, and a send or resume to a worker in a different Run is refused (`This caller coordinates Run run_abed637141e6, not run_bc96d77ea101`). Worker ctx_13ca8a491195 was started on 3 Dec at 19:42 UTC in run_bc96d77ea101, and the resume on 4 Dec at 04:28 UTC came while the caller was bound to run_abed637141e6. The dispatcher therefore runs `orca orchestration run-use --id <the worker's run>` before every resume, or starts all its workers in one long-lived Run with `--run`.

When to resume and when to start fresh is decided in ADR 0014.
