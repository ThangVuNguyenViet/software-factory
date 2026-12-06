# Design: a task title with a path stops the dispatcher tick (software-factory#647)

Size: **small** (one module, two builders, about 30 lines and three tests). One ticket: this issue.

## Why

The dispatcher filed software-factory#647: "a dispatcher tick raised ... an id, hash or path is outside the last Refs: line", on task
software-factory#646. The title of #646 is "The dispatcher still writes gate, stuck and rework cards to ~/.orca/bots/god/outbox that n…".
The grill gate card copies that title verbatim into its context line; the card lint finds the path, `cards.write` raises
`CardError`, and the tick for #646 stops there on every pass. `open_for_owner` runs after the card, so #646's grill page never
reaches the owner: the factory's own fix for the cards is blocked by a card.

## Diagnosis (diagnosing-bugs)

- **Reproduced** without a tick: `cards.lint(cards.name_repo(cards.gate_card(task, g), repo))` with #646's title fails for every gate
  (grill, prototype, merge) with "an id, hash or path is outside the last Refs: line"; prototype and merge fail again on the ask text.
- **Second defect found on the way:** `rework_card` clips the question to 140 characters, then `name_repo` turns "#605" into
  "software-factory#605" and the question is 151 characters, so a rework card for a long title with a bare number is refused too.
- **Same class as software-factory#643** (closed by 01a82c2): a bare `#N` in a title refused the card and raised the tick. That fix
  named the repo for numbers only; paths, hashes and dispatch ids in a title still raise.
- **Root cause:** text the dispatcher does not write (an issue title, a worker's prompt) goes into a card unprepared, and a lint refusal
  is an exception that stops the whole task's tick, including the page the owner actually uses (cards are no longer posted since
  software-factory#605; post-cards runs notes_only).

## Decisions

Owner, 6 Dec 2026, on the grill page: Q1 "B. Clean the title, and a card that is still refused is written to the loop log while the tick goes on to open your page" (accepted the recommendation); Q2 "Approve spec". Diagram: `docs/647-card-title-stops-tick-visual.html`.

| Option | User experience | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| A. Clean the title only | good | mixed | mixed | good |
| **B. Clean the title, and a refused card never stops the tick** | good | good | good | good |
| C. No fix here; software-factory#646 removes the cards | poor | mixed | poor | good |

- A leaves the next unforeseen title shape (a URL fragment, a marker) to raise again, as #643 then #646 showed.
- C cannot land on its own: #646 is the task this bug blocks.

## The change

1. One card-safe title in `dispatcher/cards.py`, used by every card builder (`gate_card`, `rework_card`, `stuck_card`):
   name the repo on bare numbers first, then replace paths, hashes and ids with "…" (`scrub`), then clip. Naming before clipping keeps
   the question within 140 characters.
2. `cards.write` keeps its lint, but a refused card no longer raises: it returns `False` and the tick records one `card-refused`
   action (task, kind, the reasons) in the loop log; the tick goes on to open the owner's page. `CardError` stays for callers outside
   the tick that want it (`report` relays already check worker text first and bounce it).

## Interfaces and seams

```python
# dispatcher/cards.py
def shown_title(task, limit: int) -> str:
    """The task title as a card shows it: repo named on bare #N, paths/hashes/ids replaced by '…', clipped to limit."""

def write(outbox: Path, task, card: dict, limits: fmt.Limits = fmt.Limits(), kind: str = '') -> bool | list[str]:
    """True written, False unchanged; a list of lint reasons when the card is refused (nothing written, nothing raised)."""
```

In `bin/dispatch` the three tick call sites (stuck, rework, post-card) turn a refusal into `say(task, 'card-refused', kind=..., reasons=...)`
and continue. The CardError branch in the tick's `except` stays for any other caller.

## Test plan

- Regression, red first: a gate card (grill, prototype, merge), a rework card and a stuck card for a task titled with #646's title
  lint clean and are written; the written text has no `~/.orca` path.
- Regression: a rework card whose title is about 140 characters with a bare `#605` keeps its question within 140 characters.
- Tick level (`tests/test_dispatch_fmt.py` style, the CLI against the fake gh/orca): a task with #646's title at the grill gate ticks
  without an `error` action and its grill page is opened (`open_for_owner` reached).
- The existing raw-marker test (`test_a_gate_card_with_a_raw_marker_title_is_refused_before_it_is_written`) changes from an `error`
  action to a `card-refused` action; no card file is written either way.
- `python3 tests/run_all.py` green.

Verification run: none at user level (no screen or owner flow changes beyond the page now opening). No formal model: no state
machine or concurrency changes; one pure function and one return value.

## Out of scope

- Removing gate, stuck and rework cards altogether: that is software-factory#646, which this fix unblocks.
- Changing the lint rules in `dispatcher/fmt.py` for worker reports.
