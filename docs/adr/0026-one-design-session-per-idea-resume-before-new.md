---
status: accepted
date: 2026-12-06
decided-by: owner (6 Dec 2026, round 1 "okay agree", through the coordinator)
amends: ADR 0024 (when the design session ends)
---

# One design session per idea, resume before new

The owner's model: a vague idea goes to one grilling session that grows (100 questions and more, ideas evolve), which files N tickets for N implementors and N review pages. Until now every idea GOD heard became a new `step:grill` issue and a new design session, and the design session ended once it filed its tickets. That broke the older rule "resume a warm, related session before starting a new one" and asked the owner again what he had just decided.

## Decision

1. **A design session stays open** until the owner closes it or every ticket it filed is merged or closed (owner, 6 Dec 2026). No restart for size; its cost shows in `dispatch stats`. A later approval is filed as a new child: `dispatch file-change "<ticket>" --repo R --from <its dispatch id> --parent <issue>`. The child lists itself on the parent, names `Parent #N`, and arrives approved with the session recorded as its design session, so its implementor starts and nobody grills him again. When the last ticket is done the tick closes the tracker and stops its session (`end_trackers`); the tracker is marked once in its block, so its last ticket merging never makes it a task again.
2. **A change settled with the owner arrives settled** (owner, 6 Dec 2026): a session that already grilled it with him files it with `--settled --decided "<his decisions, in his words>"`. It arrives with `approved:grill`, the state comment carrying his words, and the filing session recorded as its design session, and goes to an implementor. The filing session judges whether it is settled; if not, it grills it itself as a new round.
3. **GOD decides where an idea goes; code gives the facts** (owner, 6 Dec 2026: judgement calls go to the model with goals and context, judged by outcomes and retros, not by rule sets). `dispatch sessions --open [--repo]` lists each open design session (topic, intent, design doc, tickets and their files, warm or cold, last activity) and each live deep dive with its resume line. GOD's SOUL says: resume the related open session; start a new one only when nothing open is about the same thing; when unsure, pick and say why in one line. `dispatch route` carries the decision out (a new round for that session, or a new session) and records it with its reason in `<state>/routes.jsonl`; a redirect by the owner is recorded against the decision it corrects (`--redirect-of`). `dispatch stats` counts them.
4. **The same check at intake for issues filed by code** (audit A4): a retro cause, a failure or a bad outcome reaches the tick as a new `step:grill` issue. When its repo has an open design session, the tick asks the cheap model once, with the same facts and the same guidance text GOD reads (`route.GUIDANCE`), records the answer with its reason, and either sends it to that session as a round or lets it start its own. GOD's own filings carry their route id, children name their parent and settled changes are approved, so none is asked twice.
5. A failure in a task's own run goes back to that task's session (audit A3); only a failure with no task, or the factory's own, becomes a new issue, which then passes the intake check.

There is no files-first routing rule, no override syntax and no test that pins which session an idea must go to. When replays of the recorded decisions show Haiku often wrong on one decision type, the go/no-go report names it and the owner decides whether that turn moves to Sonnet; there is no automatic upgrade (owner, 6 Dec 2026).

## In code

`dispatcher/route.py` (`open_sessions`, `open_deep_dives`, `record`, `GUIDANCE`, `prompt`, `needs_intake`), `bin/dispatch` (`sessions --open`, `route`, `file-change --parent/--settled/--route`, `settle`, `intake`, `end_trackers`), `ledger.trackers`/`finished_trackers`, `god/SOUL.md`. Tests: `tests/test_dispatch_route.py`.
