# GOD's model gets only the mails the dispatcher did not handle (#655)

Orca can hand GOD's chat several agent mails as one **mail block**. On 6 Dec 2026 a block held two worker_done mails, a setup status, the #650 build worker's **Waiting status** and Orca's **stop notice** for that worker. `dispatch event` read the block as one mail, so the Waiting status was never noted and the stop notice filed this issue. Splitting a block into its mails and handling each in order is built by #656 (agreed with its design session, ctx_dd6561c3466c, 6 Dec 2026). This issue adds the router side on top: when a block needs judgement, GOD's model is handed only the mails the dispatcher did not handle, and nothing when it handled them all. The Today graph is at `docs/batched-agent-mail-today.html`.

Size: small (the router, one line of event output, their tests), one PR. #656 merged on 7 Dec 2026 (PR #666); the owner approved this spec the same day (last round, A: "#655 stays open as the follow-up that narrows what GOD's model sees").

## Terms

- **mail block**: one input Orca hands to GOD's chat that holds several agent mails, each under its own `──── From: … (<type>) ────` header, with Orca's `[Agent mail. …]` footer at the end. Avoid: batch event, digest.
- **Waiting status**: a worker's status mail whose subject starts with `Waiting`, sent before it ends its turn on a long run; its next stop is not a failure. Avoid: heartbeat.
- **stop notice**: Orca's escalation saying a worker ended its turn without worker_done ("Worker stopped without reporting"). Avoid: crash.

## Why

The owner's issue: "A run failed: worker ended without worker_done", filed by the dispatcher for a worker that had said it was waiting on its test suite. The owner already ruled on 5 Dec 2026 that a waiting worker's stop is no news ("Worker stopped without reporting" noise from workers waiting on a test run).

## Diagnosis (diagnosing-bugs)

- **Reproduced** on brother-vm with the exact block from the issue, through `bin/dispatch event` with fake gh and orca (`~/tmp/sf-655/repro_test.py`): the block is read as one worker_done of the first mail's worker (`ctx_01201e858f63`, paino#165), with PR 168 from paino's text and the review page `software-factory-pr-651` from #647's text (crossed mails). The Waiting status inside the block is not noted. The stop notice handled on its own afterwards files `no-worker-done`.
- **Cause**: `frontdesk.parse_mail` takes the first header's type, the first `ctx_` id, and the first PR and review page anywhere in the text; `god/router/core.mjs` passes the whole input to `dispatch event` as one mail.
- **Not pinned down**: the filed issue's log is the whole block with "Task it hit: none known"; neither filing path does exactly that on this block today, and the dispatcher's own logs are on the Mac, not reachable from brother-vm. Both paths read a block as one mail, and #656's split closes them both.
- **Already right**: one mail at a time (the Waiting status is noted, the later stop dropped, `tests/test_dispatch_fixes.py`); the loop's own mail check reads mails one by one (`askrelay.relay`).

## Locked decisions

### Q1. What #655 builds, now that #656 splits the mail block (owner, 6 Dec 2026: accepted the recommendation)

| Option | User experience | Technical correctness | Risk | Recurring cost |
| --- | --- | --- | --- | --- |
| **A. #655 adds the router side: GOD's model is handed only the mails the dispatcher did not handle, nothing when it handled them all; built after #656** | **good** | **good** | **good** | **good** |
| B. Close #655 as fixed by #656 | mixed | mixed | mixed | good |
| C. #655 builds the split itself and #656 drops it | good | good | poor | good |

**Decision: A.** #656 stops the false fix issues; A closes the last way a handled mail is acted on twice (a PR recorded twice, a report relayed twice) and saves model turns, since a block of only routine mail never wakes GOD. Its only cost is the ordering: it waits for #656.

Rejected: B leaves the model seeing mails the dispatcher already handled whenever one mail in the block needs judgement (pick it only if GOD's rules made it ignore handled mails and that held in practice). C would have two sessions building one change (pick it only if #656 is held or rejected).

## Routine choices

- Q2 (owner, 6 Dec 2026: accepted): the real block from this issue is kept as a test fixture, and the router is tested with it; no synthetic-only tests.

## Interfaces and seams

The split lives in one place, Python (#656). The router never parses mail headers itself; it acts on what `dispatch event` reports.

Since #666, `bin/dispatch event` splits the input with `frontdesk.split_mail` and prints one JSON line per mail, in order; `god/router/core.mjs` `route` skips the model only when every line has `handled` not false, else hands the model the whole input. This change adds one summary line at the end of `event`'s output (the tick that follows may print more lines; the router finds the summary by its `action`):

```python
# last stdout line of `dispatch event`, after the per-mail lines #656 prints
{"action": "event-block", "mails": 5, "handled": 5, "rest": ""}
# rest: the unhandled mails' text, each with its own header, in their order, plus the block's
# [Agent mail. ...] footer when rest is not empty; "" when every mail was handled
```

`god/router/core.mjs`:

```js
// route(text, run, orca) -> { handled: boolean, log: string, text?: string }
//   handled true            -> the model is skipped (as today)
//   handled false, text set  -> the model gets `text` (only the unhandled mails)
//   handled false, no text   -> the model gets the input unchanged (as today: not mail, or an older dispatch)
export function route(text, run, orca = null) { /* reads the event-block line */ }
```

`god/extensions/god-router.ts`, in the `input` handler:

```ts
if (!result.handled) return result.text ? { action: "transform", text: result.text } : { action: "continue" }
```

A single mail behaves exactly as today (an `ask` still continues to the model whole). If `dispatch event` prints no `event-block` line (an older dispatcher, a crash), the router falls back to today's rule on the first line.

## Test plan

- `tests/fixtures/mail/655-block.txt`: the block from the issue, verbatim.
- `tests/test_god_router.mjs` (red first, against a fake `run`):
  - the 655 block with every mail handled: `handled: true`, the model gets nothing, one `dispatch event` call with the whole block on stdin;
  - the 655 block plus an `ask` mail, `rest` holding only the ask: `handled: false`, `text` is the ask with its header and the footer, and none of the worker_done or status text;
  - a single `ask` mail: unchanged, continues whole;
  - no `event-block` line: today's behaviour.
- `tests/test_dispatch_fixes.py` (or #656's file, wherever its block test lives): the 655 block through `dispatch event` ends with `{"action": "event-block", "mails": 5, "handled": 5, "rest": ""}` and files no fix issue.
- Full suite: `python3 tests/run_all.py`.
- Verification: no user-level verification run (no screen or owner flow changes; the owner sees fewer false fix issues) and no formal model (parsing and routing, not a state machine or retry logic). The fixture tests are the proof.

## Out of scope

- Splitting the block and the per-mail handling in `dispatch event` (#656).
- A stop notice from a worker that sent no Waiting status (#656).
- Changing how Orca delivers mail.

## Risks

- The tick after the mails prints lines of its own; the router must pick the summary line by `action`, never by position.
- A transform hands the model less than the raw input; the full block is still in `router.log` for GOD to read when asked "what happened".

## Deferred

None.

## Open threads

- Which path actually filed #655 with no task is not known (Mac logs). Reopen only if a block-shaped fix issue is filed again after #656.
