---
status: accepted
date: 2026-12-08
decided-by: owner (GOD chat, 8 Dec 2026, sf#868)
---

# Factory work answers its own grill and merge gates

The owner, 8 Dec 2026: "for any software factory work: auto merge & auto approve grill based on recommendations. I'm too tired of keep working on that". software-factory's tasks opened a grill page and a review page in his Chrome like every product repo's, and eleven factory tasks sat at the grill step that day.

**Decision.** `auto_gates` in dispatcher.yaml lists the repos whose grill and merge gates get no owner page (today: software-factory). For such a repo `steps.next_action` never returns a PostCard at either gate, so no page opens and nothing is on his waiting list.

- Grill: the design session is briefed to answer each question with its recommended option, write that answer on the grill-with-ui page, finish the rounds and the design doc (with its Constraints section) as usual, and run `bin/dispatch approve <task> grill --by auto --session <folder>`. The Approve spec round and Constraints checks still run at approve. A session whose page was already up (started before this change) is told once, by the message `grill-auto`, to finish the grill that way.
- Merge: after the pre-merge conflict check (ADR 0031, unchanged), `bin/dispatch` records approved:merge with the owner's words once the PR's checks are green, and the merge runs as every merge does (`gh pr merge --merge`, one at a time per repo). A pending or failed check holds the merge at the gate with no page.

The implementor still builds the review page (the record of the head), and the prototype gate for screen work is unchanged: the owner named only the grill and the merge.

**Rejected.** Recording the grill approval from the tick by reading the session's state.json: the session lives on the machine it runs on, and only the session knows when its last round is written. Skipping the grill step: every task is still grilled (ADR 0013), only the answers change hands.
