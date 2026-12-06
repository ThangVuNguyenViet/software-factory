# Remove the dispatcher's unread owner cards (sf#646)

Design session for ThangVuNguyenViet/software-factory#646, 6 Dec 2026. Grill page session:
`~/.grill-with-ui/sessions/Users-vietthangvunguyen-Workspace-software-factory/20261206-135150` (Today graph: `today.html` there).

## Summary

Since #605 every owner decision is a Chrome page (grill, prototype, review, one-question ask pages), and Orca's Needs you is a one-line
pointer to the page (ADR 0012 note, 6 Dec 2026). The dispatcher still writes a **card** to `~/.orca/bots/god/outbox/` for every gate,
stuck worker and stopped task; `post-cards` runs notes-only and skips every one, so 17 cards sit there unread. `dispatch reply` (called by
GOD's router for an answer on an Orca item) still maps that answer to a card's options. This change removes the card as a record, the
outbox with it, the posting step, the item-answer path, and their tests. Nothing the owner sees changes; the ask pages, the waiting list and
the Needs-you pointer stay exactly as they are.

## Terms

- **card**: a JSON file the dispatcher writes to GOD's outbox for a gate, a stuck worker or a stopped task, meant to be posted as an Orca
  Needs-you item with options. Avoid: ask, page.
- **ask page**: a one-question page in Chrome where the owner answers; listed on the waiting list, mirrored to Needs you as one line and a
  link. Avoid: card.

## Why

Issue text: "The dispatcher still writes gate, stuck and rework cards to ~/.orca/bots/god/outbox that nothing posts since #605 (every owner
decision is a Chrome page; post-cards runs notes_only, so 18 cards sit there). Remove the card as a record."

## Decisions

Owner, grill round 1, 6 Dec 2026 (all three recommendations accepted on the page):

- **Q1, does any of the outbox stay: A, remove it entirely.** No cards, no `post-cards`, no unused report relay (`dispatch report`).
  Rejected B (keep the outbox for worker-report notes): nothing writes a report card, so it would keep a posting step and its tests alive
  for a path with no traffic. Reopen if worker reports should land on Orca items again and a worker actually sends them.
- **Q2, the 17 cards on disk: A.** The first tick after the merge deletes `outbox/` and `posted/` once and logs it (`cleanup`, the
  folder names). Rejected: leave them (B), move to leftovers (C); every decision they stood for is on an ask page, the waiting list and
  the issue.
- **Q3, an answer typed on a Needs-you item: A.** It reaches GOD's chat as free text and GOD points to the page; only the page records a
  decision. Rejected B (a typed Go or Merge on an item approves the open page's gate): the page carries the context the decision rests
  on, the item does not.

## Verified facts (main 6dd8958, GOD state 6 Dec 13:50)

- Card writers in `bin/dispatch` `step_task`: stuck (`cards.stuck_card`, kind `stuck`), stop after max rework (`cards.rework_card`, kind
  `rework`), gate (`cards.gate_card` on `steps.PostCard`, logged as action `post-card` only when the file changed).
- `cards.clear` / `clear_rework` callers: `reply`, `answer_rework`, `carry_out_ask` (prototype Go), the approve path (~l.815, 868, 1852).
- `cards.prune` runs in the tick for closed tasks.
- `post_all` (bin/dispatch) calls `frontdesk.post(notes_only=not DISPATCH_POST_CARDS)`; it runs after `event` and as `dispatch post-cards`.
- Report cards: written only by `dispatch report` (`cards.report_card`); no brief, script or hook calls `dispatch report`, and loop.log has
  0 `relay-report` and 0 `post-item` lines. GOD's own `relay_report` tool (god/router/tools.mjs) is a different path (bot reply) and stays.
- `frontdesk._items` / `items.json` is used by `dispatcher/needsyou.py` (the Needs-you mirror). It stays; only `post`, `_put`,
  `option_for`, `APPROVES` and `task_of_item` (if unused after) go.
- `god/router/core.mjs` `route()`: an items mail (`isItemsMail` / `parseAnswers`) runs `dispatch reply` per answer; `tools.mjs`
  `DISPATCH_VERBS` allows `reply` and `post-cards`; `god/SYSTEM.md` lines 3 and 6 describe cards.
- `dispatcher/gate.py` `QUIET = ('wait', 'post-card')`.
- The outbox on disk: 17 files (14 grill, 1 prototype, 1 merge, 1 retro); `~/.orca/bots/god/posted/` holds the post marks.

## Design

1. **The gate log.** `steps.PostCard` keeps its name in `steps.py` (it is the "a gate waits on the owner" action) but the tick writes no
   file: it calls `open_for_owner` as today and says one quiet action `gate-open` (gate, url) only when `focus.focus` opened the page for
   the first time (the `opened` value it already returns). `gate.QUIET` becomes `('wait', 'gate-open')`.
2. **Stuck and stopped.** The stuck branch keeps its ask page (`askpage.create(... 'stuck' ...)`) and its `stuck` action without
   `written=`; the stop branch keeps `owner_asks` and its `stop` action without `written=`.
3. **Delete** `dispatcher/cards.py` except the helpers other code uses (`clip`, `scrub`, `name_repo`): move those three into
   `dispatcher/fmt.py` (or a small `dispatcher/text.py`) and repoint callers (`cards.clip`, `cards.scrub` in bin/dispatch).
4. **Delete** in `bin/dispatch`: `post_all`, the `post-cards` and `reply` sub-commands and their help lines, `reply()`, the card
   clears in `answer_rework` (it stays: the stopped ask page calls it), `carry_out_ask` and the approve paths, `cards.prune` in the tick,
   and `dispatch report` with its relay (`report()`, `bounced/` report markers) per the decision on Q1.
5. **Delete** in `dispatcher/frontdesk.py`: `post`, `_put`, `option_for`, `APPROVES`, and `task_of_item` when nothing else uses it.
   Keep `item_for`, `_items`, `_save_items`, `parse_mail`, `owning`, `DISPATCH`.
6. **GOD's router**: drop the items-mail branch in `god/router/core.mjs` (`isItemsMail`, `parseAnswers` and the `reply` call), so an
   answer typed on an Orca item reaches GOD's model as free text; drop `reply` and `post-cards` from `DISPATCH_VERBS`; rewrite
   `god/SYSTEM.md` lines 3 and 6: the dispatcher opens pages, the owner decides on pages, a text typed on a Needs-you item gets a short
   reply pointing to the page; GOD records nothing from it. `sf-install`/`god-install` copies the new GOD files as today.
7. **The files on disk** (Q2): the tick removes `state/outbox` and `state/posted` when present, once, and says `cleanup` with what it removed.
8. **Docs**: ADR 0012 gets a second note (6 Dec 2026): cards are gone; Needs you is a pointer only. ADR 0015 (grill round is one Orca card)
   gets a "superseded by 0020 and #646" note if it does not have one. `sdlc/WORKFLOW.md` and `bin/dispatch` help: remove card wording.

## Interfaces and seams

```python
# bin/dispatch, step_task, the PostCard branch after the change
elif isinstance(act, steps.PostCard):
    task = fetch_page(task)
    url, first = open_for_owner(task, act.gate, state)      # first: focus.focus opened it now
    if first:
        say(task, 'gate-open', gate=act.gate, url=url)
    ...

# dispatcher/gate.py
QUIET = ('wait', 'gate-open')

# dispatcher/fmt.py (moved from cards.py, unchanged bodies)
def clip(text: str, limit: int) -> str: ...
def scrub(text: str) -> str: ...
def name_repo(value, repo: str): ...
```

```js
// god/router/core.mjs: route() keeps the needs-you nudge and worker mail; an items mail is not handled by code
export const DISPATCH_VERBS = ['status', 'adopt', 'state', 'event']   // tools.mjs
```

## Test plan

Rewrite against the page and the loop-log action; delete what tests card posting or reply-by-card.

- Delete: `test_dispatch_frontdesk.py` card posting and reply tests (`test_the_grill_ready_card_is_one_needs_you_item...`,
  `test_a_card_becomes_one_item...`, `test_a_report_card_is_a_comment_with_the_file`, `test_orcas_tip_is_reported_not_swallowed`,
  `test_go_answer_records...`, `test_the_same_event_twice_approves_once`, `test_change_and_hold_pass_no_gate`,
  `test_free_text_is_not_handled...`, `test_an_answer_on_an_unknown_item...`); `test_dispatch_cutover.py`
  `test_only_a_bot_writes_items_leaves_the_card_for_the_next_post`; `test_dispatch_fmt.py` report-card tests (with `dispatch report`);
  `test_dispatch_askpage.py` `test_a_leftover_gate_card_is_never_posted_to_orca`; `test_dispatch_rework.py` card-reply tests
  (`send_back_on_the_card`, `close_on_the_card`) unless they are rewritten as the stopped ask page's Send back and Close (preferred: rewrite).
  `tests/test_god_router.mjs` item-answer tests become one test: an items mail is not handled by code (handled false, no dispatch call).
  `tests/test_god_tools.mjs` `deniedDispatch` list loses `reply` and `post-cards` and denies them.
- Rewrite: tracer, grill, merge, checks, ui, rework, askpage tests that assert the card file: assert instead that the waiting list /
  ask page exists and that the tick said `gate-open` once (first open) and nothing on the next tick; the stuck test asserts the stuck ask
  page; the rework stop asserts the stopped ask page. The fmt tests that lint a gate card's title move to whatever now carries the title
  (the ask page / waiting-list entry) or are deleted if nothing lints it.
- New: a tick with an outbox folder present removes it (per Q2) and says so once; a second tick says nothing.
- `python3 tests/run_all.py` green; `node --test tests/test_god_*.mjs` green.

Verification: no user-level verification run (the owner's screens do not change: pages, waiting list and Needs you are untouched) and no
formal model (this removes a path; no new states, retries or concurrency). The implementor's proof is the test pass plus one live tick on
the Mac after merge showing no outbox, `gate-open` on a newly opened page, and no `post-card` lines.

## Size

Small: one PR, about 300 lines removed and 15 tests rewritten or deleted, no UI. No `/to-tickets`.

## Out of scope

- The ask pages, the waiting list, the Needs-you mirror (`needsyou.py`) and `items.json`.
- GOD's own `relay_report` tool (bot reply in GOD's chat).
- Report lint in `fmt.py` used by other checks (only the card lint goes).

## Risks

- A path still reading `cards.path_for` that grep missed: the deletion of `cards.py` makes it an import error the suite catches.
- The router change ships through `god-install`; a stale GOD core.mjs on a machine would still call `dispatch reply`, which then fails as
  an unknown command (handled false), so the answer falls back to GOD's model: harmless.
