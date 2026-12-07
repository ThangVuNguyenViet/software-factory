---
status: superseded by ADR 0020 and #646 (no cards at all, 6 Dec 2026)
date: 2026-12-04
decided-by: owner (GOD redesign grill, round 3: "okay agree")
---

# A grill round is one Orca Needs-you card

In Orca, each grill round is one Needs-you card on the task's item. Each frontier decision is its own `--ask`: a short question under 140 characters ending in "?", options written as `label | why`, and the recommended option marked with `--recommended`. Background goes in `--comment`, and prototype screenshots go in with `--file`. A worker writes the round to a file, and GOD's chat posts it word for word, because only a bot can write items from its own chat. Orca replaces any unanswered questions when a new set is posted, so the next round re-posts the ones still open. The change goes into `batch-grill-me` as an Orca section; outside Orca, the chat format stays as it is.

**Rejected:** one card per question; the worker's own `orchestration ask` (one question at a time, no recommendation); a separate `orca-grill` skill; waiting until every question is answered before the next round.
