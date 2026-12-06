# A worker that waits on its test run is not a stopped worker (sf#656, folds sf#655)

Summary: when a worker ends its turn to wait on a long run, Orca sends a stop report, and today the dispatcher files a factory fix issue for it (sf#656 on carehub#1190's build worker, sf#655 on a batched delivery). Two changes: the dispatcher reads every mail in a delivery, in order, so a Waiting note is never lost behind another mail; and a first stop report with no Waiting note asks the worker once ("waiting, done or stuck?") instead of filing; only a second silent stop of the same worker files the fix issue as today. Size: small, one PR, built from this doc. The proposal graph is `docs/stopped-worker-waiting-visual.html`.

## Terms

- **Delivery**: one batch of Orca mail handed to GOD's chat at once; several mails from several workers. _Avoid_: message.
- **Stop report**: Orca's "Worker stopped without reporting" mail (type escalation, payload `stopReason: finished`). _Avoid_: crash, failure.
- **Waiting note**: a status mail whose subject starts with "Waiting:"; a stop report for that worker within 6 hours is no news. _Avoid_: heartbeat.

(Also in GLOSSARY.md.)

## Why

The owner (5 Dec 2026): "Worker stopped without reporting" noise from workers waiting on a test run. The Waiting note rule (5bed122) was meant to end it, yet on 6 Dec two fix issues were filed one second apart for exactly that noise, each starting a design session.

## Diagnosis (diagnosing-bugs)

- **Loop**: `~/tmp/656/test_repro_656.py` on brother-vm drives `bin/dispatch event` (the router's entry) with the real 6 Dec mail shapes, through the existing `tests/test_dispatch_fixes.py` harness.
- **Red**: `test_a_waiting_status_batched_after_other_mail_then_the_stop`: a delivery of another worker's worker_done followed by the Waiting note, then a delivery with the stop report alone, files a fix issue. Cause: `frontdesk.parse_mail` takes the first header's type and the first `ctx_` id of the whole input, so `event` handles only the first mail of a delivery; the Waiting note behind it is never recorded.
- **sf#655**: its log tail is one delivery of five mails (two worker_done, a setup status, a Waiting note, the stop report of that same worker). Only the first worker_done was handled; the stop was filed with no task known.
- **sf#656**: its log tail holds the stop report alone. Either the build worker's Waiting note went in an earlier delivery behind another mail (cause 1), or the worker never sent it (its last line, "I'll wait for the test suite to finish.", names no note). GOD's `router.log` on the Mac would tell; it is not reachable from brother-vm. The fix covers both.
- Hypotheses ruled out: the brief lacked the Waiting rule (WAIT_BRIEF is in every brief since 5bed122); the Waiting note carries no worker id (Orca adds `dispatchId` to a worker's status payload, seen in the sf#655 log).

## Locked decisions (owner, 6 Dec 2026, accepted on the grill page)

### Q1: read every mail in a delivery

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The dispatcher splits each delivery and handles each mail in order** | good | good | good | good |
| B. GOD's chat splits and calls the dispatcher once per mail | good | mixed | mixed | good |
| C. Leave it, fix only the missing note | poor | poor | poor | good |

**A.** One place reads mail and one test drives it with the real shapes; GOD's chat stays a pass-through. B lost: the router would grow rules of its own. C lost: anything behind the first mail (a second worker_done, a question) is lost too.

### Q2: a stop report with no Waiting note asks the worker once

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Ask the worker once; a second silent stop files** | good | good | good | mixed |
| B. Wait 45 minutes and look at Orca's worker state | mixed | mixed | mixed | good |
| C. Read the worker's last line for "wait", "suite", "bg_run" | good | poor | poor | good |
| D. Keep today's rule (first stop files) | poor | mixed | good | poor |

**A.** The worker is the only one that knows whether it is waiting; its answer is a fact. B lost: a suite longer than the window still files, and a real stop is found late. C lost: a guess, and a worker whose background job died stays silent for good. D lost: a design session per false report. Weakest axis of A is cost: one extra turn per forgetful worker.

### Q3: this issue carries both parts

**A.** sf#656 builds the delivery split and the ask-once rule in one PR; sf#655 closes as a duplicate when it merges (its session was told on 6 Dec). B (two stacked PRs on the same lines) lost.

## Spec

### 1. Split a delivery (bin/dispatch `event`, dispatcher/frontdesk.py)

- `frontdesk.split_mail(text) -> list[str]`: cut the input at each Orca header line (`──── From: <sender> (<handle>) [..] (<type>) ────`). Each piece runs from its header to the line before the next header. Orca's trailing note (`[Agent mail. ...]`) is not a mail and is dropped. Text with no header (a nudge, the owner's words) is one piece, unchanged.
- `event()` handles each piece with today's single-mail logic (move it into `event_one(config, state, text) -> dict`), in order, and prints one JSON line per piece, each with `handled`. A status piece (Waiting note) is recorded before a stop report later in the same delivery is judged.
- god/router/core.mjs `route`: the delivery is handled (no model turn) only when every line printed has `handled` not false; any unhandled piece sends the whole delivery to GOD's chat, as today for a single mail.

### 2. Ask once (dispatcher/askrelay.py, both escalation paths)

```python
def stop_verdict(state: Path, dispatch: Optional[str], text: str, now: Optional[float] = None) -> str:
    """'quiet' (a Waiting note in the last WAIT_HOURS), 'ask' (no note, this worker not asked in the last WAIT_HOURS),
    'file' (asked already and silent again), or 'other' (not a stop report: today's path)."""

def note_asked(state: Path, dispatch: str) -> None:      # <state>/asked-stopped/<dispatch>.json {"at": ...}
```

- Both callers use it: `event` in bin/dispatch (the router path) and `askrelay.relay` (the loop's mail path, via `file_escalation`).
- `'ask'` with a known worker (`frontdesk.owning` finds the ref): `workers.send(ref, "Your turn ended without worker_done", body, task_id=task.id)` with the body: "Orca reports that your turn ended without worker_done. If you are waiting on a long run, send your Waiting note (`orca orchestration send --type status --subject "Waiting: <what runs>" --body "<what you do when it ends>"`) and end your turn. If you are done, send worker_done. If you are stuck, say why with `bin/dispatch ask` or an escalation." Then `note_asked`. Print `{"action":"event","type":"escalation","handled":true,"asked":true}`. No fix issue.
- `'ask'` with no known worker: today's path (classify, file or GOD's judgement); there is nobody to ask.
- `'file'`: today's path (`fixes.classify`, `failed()`), unchanged.
- A Waiting note or a worker_done from that worker clears nothing explicitly: a later note makes `'quiet'` win, and the asked record expires after `WAIT_HOURS` (6).
- `waits_for_owner` (a task already waiting on an owner page) still drops a stop report first, as today.
- Only the `no-worker-done` kind is asked; network, provider, not-ready and the rest keep their rules.

## Test plan

Evidence kind a (tests at the `bin/dispatch event` seam, the router's real entry, with fake gh and orca, as in `tests/test_dispatch_fixes.py`), each written red first:

1. A delivery of another worker's worker_done plus a Waiting note, then a delivery with that worker's stop report: no fix issue, the stop is dropped (the repro).
2. The sf#655 delivery verbatim (two worker_done, a setup status, a Waiting note, the stop report): both worker_done are recorded, no fix issue.
3. A stop report with no Waiting note: the worker gets one message (orca send to its dispatch), no fix issue; a second stop report of the same worker files one fix issue.
4. A stop report for an unknown worker: today's behaviour (unchanged).
5. A delivery whose second mail is a question: the router reports it unhandled (core.mjs test in `god/router`).
6. `askrelay.relay` with a stop report and no note asks too (the loop path).

No verification skill run: the change is in mail handling with no screen or user flow. No formal model: the rule is two states per worker (asked or not) with a 6-hour expiry, fully covered by tests 1 to 4.

## Out of scope

- Changing how Orca batches mail, or the Pi worker-mail filter (hooks/pi/worker-mail-filter.ts) for other sessions.
- Making the brief's Waiting rule stricter; the ask-once rule is the safety net.
- What a fix issue looks like once filed.

## Risks

- A worker woken by the ask spends one turn; a stuck worker is found one round later than today.
- A delivery format change in Orca (the header line) would make the split see one mail, which is today's behaviour, not worse.

## Deferred / open threads

None.
