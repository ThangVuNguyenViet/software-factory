# Worker mail batches and stops that are no news (sf#626, sf#627)

GOD's chat sometimes receives several Orca mails as one input (Pi joins mail that queues while GOD is busy). The router
(`god/router/core.mjs`) sends that whole text to `bin/dispatch event`, which reads it as one mail: the type from the first header,
the worker from the first `ctx_` id anywhere in the text. On 5 Dec 2026 (20:59 to 21:01 UTC, `~/.orca/bots/god/router.log`) this
filed two false fix issues: #626 with "Task it hit: none known" for two design sessions idle on their grill pages on purpose
(carehub#1146, carehub#1157), and #627 naming carehub#1179 for what was paino#144's real blocker escalation. This fix splits a
batch into single mails in the router, and widens the no-news rules for a stop. It closes #626 and #627. Approved by the owner on the
grill page on 6 Dec 2026 (every recommendation accepted, "Approve spec").

## Terms

- **batch**: several Orca mails that arrive in GOD's chat as one input, each starting with a `──── From: … (type) ────` header.
  Avoid: bundle, digest.
- **stop**: Orca's "Worker stopped without reporting" escalation: a worker ended its turn without worker_done. Avoid: crash, failure.
- **design session**: the grill-role worker of a task (ADR 0024, 0026); it waits on the owner's page and stays open after the spec is
  approved. Avoid: grill worker.

## Why

A worker waiting on the owner on purpose was filed as a factory failure, and a real blocker (paino#144: "sent to prototype but has no
screens") was turned into a fix issue under another task's name instead of reaching GOD. Fix issues carry `step:grill`, so each false
one starts a design session and costs a model run.

## Decisions (owner, 6 Dec 2026, all accepted as recommended)

1. **Split in the router (Q1, option A).** `route()` in `god/router/core.mjs` splits the input at each mail header
   (`──── From: … (type) ────` or `From: <worker> (<type>)`) and runs `dispatch event` once per mail. Mail the dispatcher handles is
   dropped from the input; the mails it does not handle go on to GOD's chat alone, through Pi's input `transform`
   (`{ action: "transform", text }`), so GOD never reads mail already handled. If nothing is handled the input continues unchanged;
   if all is handled the input is `handled`. Each mail's result is one router.log line.
   Rejected: B (split inside `dispatch event`, whole batch to GOD when any mail is unhandled: GOD re-reads handled mail, more tokens);
   C (only read the dispatch id from the Payload line: the type and the stop text still mix across mails).
2. **Dispatch id per mail.** Inside one mail, the dispatch id is the Payload's `dispatchId` when present, else the first `ctx_` id in
   that mail. (`frontdesk.parse_mail` on a single mail.)
3. **Stops that are no news (Q2, options A, B and C):**
   - A. A design session's stop (the worker ref's role is `grill`) once its task has a grill page (`grill-page` artifact), before and
     after the grill gate is approved. It waits on the owner or stays open by design (ADR 0024). Before its page is up, a stop still
     files.
   - B. A "Waiting:" status that names only the terminal handle (`term_…`, no ctx id) is kept by handle as well
     (`state/waiting-workers/<handle>.json`); a later stop is quiet when its Payload `handle` (or its dispatch id) has a Waiting status
     in the last 6 hours (`askrelay.WAIT_HOURS`).
   - C. A stop of a worker that no dispatcher task owns (`frontdesk.owning` gives no task) is not filed: `event` answers
     `handled: false` and the mail goes to GOD's chat to judge. No fix issue ever says "Task it hit: none known" for a stop.
   - A (widened, #627 folded in; owner on the #627 grill page, 6 Dec 2026, Q2 answer A: "Facts: the worker's own page is waiting on
     you (its grill-with-ui state.json is not finished and its last round is open, or an ask page from it is unanswered), or it sent a
     Waiting status."): a stop of a worker of ANY role (grill, prototype, build, ...) is no news when
     - its task has an unfinished grill-with-ui session (the `grill-session` artifact; `state.json` read with `ui._read_state`, over
       ssh for a VM worker) whose `finished` is unset and whose last round is open, before and after Approve spec; or
     - an ask page that worker created (`bin/dispatch ask --worker <ctx>`) is unanswered; or
     - it sent a Waiting status (B), including one Orca kept only as a progress note (below).
     #627 itself was carehub#1179's prototype worker (ctx_72a1385ba887) waiting on its own grill page; the grill-only rule would
     still have filed it.
   - Fact (from the #627 session): a dispatched worker's `orca orchestration send --type status` is recorded by Orca as a passive
     task note and NOT delivered as mail, so a Waiting status may never reach the router. The note is readable as `progress` in
     `orca orchestration worker-show --dispatch <ctx> --json`; a `progress` note starting with "Waiting" (within `WAIT_HOURS`) counts
     as the Waiting status when a stop arrives.
   - Everything else is unchanged: a stop with no explanation (a build worker dying mid-run, no Waiting status, no owner page) still
     files one fix issue, deduped by signature.
   Rejected: D (never file a stop: a dead worker would go unseen).
4. **#627 is closed by this fix (Q3, option A).** Its filing was the same batch bug; its design session folded it into #626 (one PR).
   The blocker it carried is a different rule, which already landed on main as c1d5e50 (#630 is closed by it): a grill session's Today view (`today.kind == "screens"`, `dispatcher/ui.py` around line 104) is context,
   never a sign that the task changes screens.
   Rejected: B (fix the Today rule in this PR: another part of the dispatcher, its own tests and review); C (a separate grill for #627).

## Tests (required)

- The two real 5 Dec batches, from the #626 and #627 issue bodies, as fixtures for the router (JS test next to `core.mjs`) and for
  `dispatch event`:
  - #626 batch: no fix issue; each stop is matched to its own task (carehub#1146, #1157) and dropped as no news.
  - #627 batch: the "Blocked:" escalation reaches GOD (unhandled, passed on alone), and no fix issue names carehub#1179.
- One test per no-news case (A: a prototype worker and a grill worker whose task's grill-with-ui session is unfinished, before and
  after approval, and a worker with an unanswered ask page; B: Waiting by terminal handle, and a Waiting `progress` note read from
  `worker-show`; C: unowned worker goes to GOD).
- A finished grill session (or a last round answered) and no other fact: the stop files.
- A stop with no explanation still files exactly one fix issue (existing `test_a_stop_without_a_waiting_status_is_still_a_failure`
  stays green).
- A single mail (no batch) routes exactly as today.

## Verified facts

- `god/router/core.mjs` `route()` passes the whole input to `dispatch event`; `parse_mail` uses `HEADER.search` (first header) and
  `DISPATCH.findall(text)[0]` (first ctx anywhere).
- `askrelay.note_status` needs a ctx id; a status from a terminal with no Payload records nothing (`"waiting": false` in router.log
  at 21:00:05 UTC, three times).
- `askrelay.waits_for_owner` drops a stop only while the gate is not approved; a design session after Approve spec was filed.
- Pi's `input` event supports `{ action: "transform", text }` (Pi docs, extensions.md).
- `bin/dispatch` on the Mac must run with `~/.orca/bots/god/venv/bin/python` (system python 3.15 has a broken pyexpat).

## Risks

- A design session that dies after its page is up is not filed; the owner sees no reply on his page, and his next Send resumes it.
- The header split must not cut a mail whose body quotes a header line; split only at a header at the start of a line.

## Deferred

- None.

## Open threads

- paino#144 still has `ui-session=screens` stored and sits at step:prototype on brother-vm; c1d5e50 does not clear a stored value
  (a dispatcher fix-up of that task, not this PR).
