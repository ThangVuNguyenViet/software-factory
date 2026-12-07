# sf#807: a page click ran the dispatcher's tick outside Orca

Design session of 7 Dec 2026 (grill-with-ui, one round). Today graph: the session's `today.html`; proposal: `visual.html`
(both archify, in the session folder `~/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-software-factory/20261207-123858`).

## Summary

Since ADR 0033 (7 Dec) the review page server handles each click itself by running `dispatch page-event`. For a Merge click
`page-event` records the approval and then runs a whole `tick()` in the page server's process. That process is detached from every
Orca terminal (the server is started with `ORCA_TERMINAL_HANDLE` removed, on purpose, so the page's Open-in-Orca stays the worker's),
so every Orca call in that tick is sent `--from bot:GOD`, and Orca refuses `run-use` from a caller with no live pane:
`stable_pane_required`. Each task whose step needed Orca (start or message a worker) raised, and the tick filed it as
"a dispatcher tick raised" (this issue). The fix: only the loop, which runs inside its Orca terminal, ticks. Any process outside Orca
(the page server's hook, the router's `event`, a shell) records and wakes the loop, which ticks within seconds. And an Orca refusal
that means "this process cannot coordinate" is never filed as a fix issue.

## Terms

- **Loop**: `dispatch loop`, the one long-lived process that ticks, inside the "GOD dispatcher" Orca terminal (`dispatcher/host.py`).
  Avoid: launchd tick, cron.
- **Outside Orca**: a process with neither `ORCA_TERMINAL_HANDLE` nor `ORCA_AGENT_SESSION_ID`. Orca will not let it coordinate a Run.
  Avoid: "bot caller works".
- **Wake**: a file `<state>/loop.wake` whose write makes the sleeping loop tick at once. Avoid: signal, nudge.

## Diagnosis (diagnosing-bugs)

- Reproduced from the logs, not guessed: `~/.orca/bots/god/review-sessions/ThangVuNguyenViet__software-factory-758-2f88733c/serve.log`
  shows the owner's Merge sends at 05:21:58Z and 05:22:47Z, then a full tick (classify, moves, merge of #758 at head 2f88733c, then
  `error ... run-use --id run_9846c507a3d5 --from bot:GOD: error: stable_pane_required` for #803, #804, #805, #782, #758, carehub#1207,
  and `fix-filed ... issue: 807`). The same happened on #736's Merge (`...software-factory-736-a26c55ac/serve.log`: #758, #698).
  No other review or ask page's log has it (62 checked).
- Minimised: `bin/dispatch` `page_event` -> review answer Merge -> `tick(config, state)` (around line 1255) in the page server's
  process. `workers._caller` adds `--from bot:GOD` because neither env var is set. Orca's `run-use` resolves the caller's pane
  (`orcad-server.js`, `requireStablePane`) and a bot handle has none.
- Rejected hypotheses: the loop lost its terminal (no: the loop, pid 82598 since 02:51, kept ticking and binding); Orca changed
  (no: the server is from 4 Dec and the refusal is by design).
- Harm: both PRs merged (the merge is a GitHub call). Steps that needed Orca were refused and redone by the loop's next tick; one fix
  issue (this one) was filed. The page server also contended with the loop for `tick.lock`, which delays the loop's own ticks.
- Same class elsewhere: `event()` (router mail, `return tick(...)`) and the rework page's Send back (`return tick(...)`) call
  `tick()` directly and fail the same way when run outside Orca.

## Locked decisions

Owner, 7 Dec 2026, on the grill page (send 1: q1 A, q2 A, q3 Approve spec; in chat: "agree"):

1. **q1 A: the page records the answer and wakes the loop, which carries it out within seconds.** Rejected: B, the page borrows the
   loop's Orca identity (Orca fences two processes on one identity, consumer_fenced); C, record only and wait for the next round
   (2 to 5 minutes today, #774).
2. **q2 A: an Orca "not from a live terminal" refusal stops that round, says why in its output and files nothing.** Rejected: B, keep
   filing a fix issue (it is the wrong process, not a fault in the task).
3. **q3: Approve spec.**

## Interfaces and seams

```python
# dispatcher/host.py
WAKE = 'loop.wake'
def in_orca() -> bool: ...                       # ORCA_TERMINAL_HANDLE or ORCA_AGENT_SESSION_ID set
def wake(state: Path) -> None: ...               # touch <state>/loop.wake
def nap(state: Path, every: int, sleep=time.sleep, clock=time.time) -> None:
    """Sleep up to `every` seconds in 1-second steps; return early when loop.wake is newer than the nap's start."""
# loop(): time.sleep(every) becomes nap(state, every)

# dispatcher/workers.py
NO_TERMINAL = re.compile(r'stable_pane_required|no_active_sender_terminal')
def cannot_coordinate(err) -> bool: ...          # own_run_refusal(err) or NO_TERMINAL.search(str(err))

# bin/dispatch
def tick_now(config, state) -> None:
    # unchanged when in_orca(); outside Orca: host.wake(state) and return (no tick, no run-use)
# page_event Merge (was tick(config, state)), event() (was return tick(...)), rework Send back (was return tick(...)):
#   all call tick_now(config, state) and return 0
# tick(): `if workers.own_run_refusal(err): raise` becomes `if workers.cannot_coordinate(err): raise` (never failed(), stops the tick)
# tick_now(): the own_run_refusal catch becomes cannot_coordinate
```

`dispatch tick` typed by hand outside Orca keeps working for the steps that need no Orca; when one needs Orca it stops with the
refusal printed and files nothing.

## Test plan

Regression tests (default tier, `python3 tests/run_all.py`), in a new `tests/test_dispatch_807.py` on the fake `orca` of
`tests/test_dispatch_tracer.py` (make the fake refuse `run-use`/`send`/`worker-start` that carry `--from bot:GOD` with
`stable_pane_required`, the real behaviour):

1. A Merge click handled by `page-event` with no Orca env records `approved:merge`, makes no `orca` call, writes `loop.wake`, files no
   issue. Fails today (it ticks and files).
2. The same inside Orca (`ORCA_TERMINAL_HANDLE` set) still ticks at once (the existing `tick_now` path).
3. `event` with a worker_done and Send back on the rework page, outside Orca: record, wake, no tick.
4. `tick()` where a task's step raises `stable_pane_required`: nothing filed, the tick stops at that task (like #703's test in
   `tests/test_dispatch_tick_now.py`); another Orca error is still filed.
5. `nap()` returns at once when `loop.wake` is written after it started, and sleeps the full `every` otherwise (fake clock and sleep).

Verification (judgement): no formal model and no statechart. The change removes a path (a second process ticking) rather than adding
states; the click's life is saved -> recorded -> woken -> carried out, one step each, already covered by ADR 0033's backstop. A
user-level live check instead, run by the implementor after merge: the next real Merge click on a review page is merged within about
30 seconds by the loop (its `loop.log` line), the page shows Handled, the page's `serve.log` has no `tick` and no
`stable_pane_required`, and no new "a dispatcher tick raised" issue appears.

## Out of scope

- Making `--from bot:GOD` work for `run-use` (Orca's rule, not ours).
- The loop's slow tick (#774): the wake makes the click start the next tick at once, not the tick faster.
- Closing this issue's duplicates: none were filed (one signature, one issue).

## Size

Small: about 40 lines in `bin/dispatch`, `dispatcher/host.py`, `dispatcher/workers.py`, plus one test file. One ticket, this issue;
built by its implementor.
