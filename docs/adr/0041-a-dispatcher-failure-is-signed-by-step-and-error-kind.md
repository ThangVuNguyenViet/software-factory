---
status: accepted
date: 2026-12-07
decided-by: owner (7 Dec 2026, sf#629 grill round 4, q8, from #645; accepted the recommendation)
---

# A dispatcher failure is signed by its step and error kind, a repeat folds into the recent issue, and an unreachable machine is an outage

Each fix issue starts a design session, so a repeat costs a session. #622, #633, #639 and #643 were one cause whose message named a different file each time. On 6 Dec 2026, 19:53-20:06, one unreachable-VM error (`remote_runtime_unavailable` on brother-vm) filed eight issues, #720 to #731, with one identical signature: each was closed within two minutes and a closed issue no longer held its signature.

A tick failure's **failure signature** is the step that raised it and the error's kind (the exception class, or the Orca error code), never the message text; `start-refused` is keyed the same way. A repeat of an open signature, or of one closed in the last 24 hours, is a comment with its log tail on that issue (reopened if closed). A machine the dispatcher cannot reach is an outage: retried quietly, filed once as an outage only when it lasts over 30 minutes.

Rejected: step and exception class with no hold and no outage rule (leaves the fast-close repeats), and the text signature with a 24-hour hold (file names still differ). Known cost: two bugs with the same step and error kind share one issue; each comment keeps its own log tail. Design doc: `docs/critic-child-and-unconfirmed-defaults-design.md`.
