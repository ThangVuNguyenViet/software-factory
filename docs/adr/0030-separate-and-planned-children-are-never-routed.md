---
status: accepted
date: 2026-12-06
decided-by: owner (sf#686 design session, round 1)
---

# An issue labelled separate, or a planned child, is never routed or folded

On 6 Dec 2026 carehub#1202-1205, the four children the remarketing session #1201 had just listed, were taken as new ideas: two were folded into unrelated tasks by the cheap model's guess, two were routed into #1153's session. The owner's session added `separate` and reopened them; the next tick routed all four into #1201 and closed them again. The fold check skipped `separate`; the routing check (`needs_intake`) never looked at it.

Decision (owner, 6 Dec 2026, accepted the recommendations):
- `separate` stops both checks, the fold and the routing check; the issue starts its own design session on the next tick. A reopen without the label is not read as separate.
- A planned child is a fact, not a judgement: an issue that names its parent, or whose number an open issue in the same repo lists on a list line (`- #1202 ...`, the shape `file-change --parent` and `/to-tickets` write), is never routed or folded. Routing a child back into the parent that split it undoes a split the owner approved.
- The fold guess stays with the model and learns from outcomes: its prompt asks for the same code change, never a shared topic, and the owner's reopen with `separate` is recorded as a redirect of the decision it corrects, so the replay bench re-asks it.

**Rejected:** reading any reopen as separate (sessions reopen issues too); leaving planned children to the routing model's judgement (a listed child is a GitHub fact, and losing it is a hard-rule break); dropping the fold guess (kept as the fallback if the replay bench shows it still folds on topic).
