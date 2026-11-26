# Pane bugs: Autopilot can answer a PR's Merge card, and nothing tells the asker who answered

Pane `runpane 2.4.253`, 2026-11-26. Found by software-factory's retro of 2026-11-26 (bug 4b) and sf#412. The code quoted
below is from the installed Pane 2.4.253 bundle (`resources/app.asar`).

Filed as [greenfield-inc/Pane#1766](https://github.com/greenfield-inc/Pane/issues/1766) (`runpane doctor --report`).

## Bug 1: a card can't be marked as the person's alone, so Autopilot answers a PR's Merge card

**Steps to reproduce**

1. A Session orchestrator posts a PR's decision card: `runpane notify --ui options --title "Are these changes good?" --choices
   '[{"label":"Merge at head 1a2b3c4","recommended":true},{"label":"Send it back with my note"},{"label":"Hold: leave the PR open"}]'
   --links '[{"label":"PR #1012","url":"https://github.com/o/hackathon/pull/1012"}]'`.
2. Autopilot picks it up from `runpane autopilot waiting` and runs `runpane autopilot answer <id> --choice "Merge at head 1a2b3c4"
   --because "..."`.

**Expected:** a way to mark the card as one only the person answers (for example `runpane notify --person-only`, or
`--decision pr`), and `runpane autopilot answer` refusing such a card the way it refuses a permission prompt
(`AUTOPILOT_CANNOT_ANSWER`).

**Actual:** there is no such flag. The only card Autopilot can't answer is a permission prompt ("never answers a permission
prompt … refused in code", Autopilot's guard). Autopilot's answer is delivered at once ("An answer is delivered at once, with no
hold"), so the merge runs before the person can press Override.

**Impact:** hackathon #1012 merged on 2026-11-26 on a Merge card Autopilot answered. software-factory now refuses such merges
itself (sf#412), but the card still shows as answered to the person, and the work stops with a refusal instead of waiting for them.

## Bug 2: the asker can't tell who answered

**Actual:**

- `runpane notify` returns `{answer}` (from `toResult(item, answer)`), the same shape for the person's answer and for Autopilot's.
- A profile run's history records `by: "you"` for every card answer: `answerCard()` calls `takeEdge(run, profile, step, answer,
  'you', …)`, whether the answer came from a click or from `runpane autopilot answer`. The entry has no approval id either.
- Only the approvals table knows: `answered_by` is `autopilot` for Autopilot's answer (`answerAtOnce` stores the receipt), and
  `runpane inbox` reads an empty one as the person (`by: item.answeredBy?.by ?? 'you'`).

**Expected:** `runpane notify`'s result, the profile run's history entry and the `answer:` line typed into a tab all carry
`by` (and the approval id), as `runpane inbox` already does.

**Impact:** a step that acts on the answer (a merge) has to read Pane's `sessions.db` itself to know who answered. software-factory
does that now (`pane/approvals.py`), which depends on a table Pane doesn't document as an interface.

## Suggested fix

1. A `--person-only` flag (or a `decision` kind) on `runpane notify` and `runpane report --state blocked`, kept on the item and
   shown on the card; `runpane autopilot answer` refuses such an item with `AUTOPILOT_CANNOT_ANSWER`, and Autopilot leaves it in
   the person's queue.
2. `by` and the approval id in `notify`'s result, in each profile run history entry for a card (`by` from `answeredBy`, not
   `'you'`), and in the `answer:` tab line.
3. Always record `answeredBy` for the person (`{by: 'you'}`), so an empty `answered_by` never stands for "the person".
