---
status: accepted
date: 2026-12-07
decided-by: owner (7 Dec 2026, sf#629 grill rounds 3, q5-q6, from #640; accepted the recommendations)
---

# A spec's constraints are yes/no lines at Approve spec, and the implementor asks once before building an unreviewed one

On carehub#1180 the issue body, drafted from its design session, carried four constraints (a redactor-based personal-data rule, a size cap, a 90-day expiry, staff edit and delete of memory lines). The owner reversed all four only on seeing the built screen ("no redaction, no limits, why is this hint still here, is staff managing agent memory a thing?"), and PR #1184 went through several send-backs.

Every design doc and ticket body carries a `## Constraints` section: one **constraint line** per limit, filter, cap, expiry, redaction or staff-managed control the spec adds, marked with the owner's words that decided it, or `proposed` (`None` when there are none). The Approve spec round shows each proposed line as its own yes/no question; a "no" is removed before filing. Code checks only that the section exists: what counts as a constraint is the model's judgement (owner, 6 Dec 2026). An implementor about to build a constraint the issue does not mark with the owner's words raises all of them in one batched `bin/dispatch ask` of yes/no lines and builds the rest meanwhile.

Rejected: a code grep of the spec for cap, limit, redact and the like (catches words, not constraints; the trigger if sessions keep missing constraints), and leaving constraints to the unconfirmed-defaults list at the merge card (too late: undoing a constraint changes screens and copy). Design doc: `docs/critic-child-and-unconfirmed-defaults-design.md`.
