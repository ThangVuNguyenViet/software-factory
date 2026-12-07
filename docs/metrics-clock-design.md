# The metrics clock counts only time on the queue (sf#739)

The weekly page of 6 Dec 2026 said the grill in Braise-Lab/carehub waited 228.7 h on a machine, 12% of the week's time. It did not:
224 h of it is time the metrics counted while the task was not on the dispatcher's queue at all, and the real start-up waits came
to about 15 minutes. The fix is in the counting (`dispatcher/metrics.py`): a task's clock starts when it gets its step label, a hold
is the owner's time, a tracker stops counting once its spec is approved, and the week's share clips real intervals. The weekly
issue also lists each task's hours. Number to move: carehub's grill "waiting on a machine" for the week to 6 Dec, recomputed, from
228.7 h to under 1 h. The checked statecharts (Today and proposed) are in `~/tmp/sf-739/model/` and on the grill page.

Size: small, one ticket, built from this doc.

## Terms

- **waiting on a machine**: time a task sits on the dispatcher's queue with nothing running: before its session starts, or after
  an owner answer before the dispatcher moves it. Avoid: machine time, queue time.
- **on the queue**: a task the dispatcher acts on: it carries a step label and no hold (`needs:owner`). Avoid: in the pipeline.
- **tracker**: a design issue whose spec is approved and whose tickets are filed (`ledger.trackers`); its tickets run, it stays
  open with no step of its own. Avoid: parent task.

## Why

The owner's weekly page files an issue for each of the week's three biggest shares of time or money, so a design session finds the
cause and proposes one fix (#652). This one was filed by `metrics weekly` on 6 Dec 2026: "Find the cause from these numbers and the
tasks' sessions, then propose one fix that cuts it, with the number it should move."

## Verified facts (the ten tasks' issue label histories, 7 Dec 2026)

| Task | Counted as machine wait | What really happened |
| --- | --- | --- |
| carehub#1054 | 159.0 h | Filed 27 Nov as a hand-run design; got `step:grill` 6 Dec 04:26, session started 04:27. 151 h of the week came before the label; 4.7 h after approval it was a tracker; the rest is the proportional week trim. |
| carehub#1131, #1133, #1135 | 19.8 + 19.7 + 20.1 h | Adopted 4 Dec ~10:45 with `needs:owner` (adopt --hold); released 5 Dec 06:29 to 06:49; sessions started within 2 minutes. Holds at adoption ended 5 Dec (189136c: "held items start on their own"). |
| carehub#1153 | 4.7 h | Approved 6 Dec 16:42, became a tracker; never moved by design. |
| carehub#1149 | 0.8 h | Filed 09:23; `step:grill` added 10:10; started at once. |
| the rest | 0.0 h | Started within a minute. |

Recomputed without the three faults (`~/tmp/sf-739/recompute.py`): under 0.3 h for the ten tasks. The same faults inflate the
other parts too: carehub#430 shows 134 h of agent time from before it reached the queue.

## Locked decisions

The owner, 7 Dec 2026, in the design session's chat: "agree" (to: approve the small fix so next week's issues point at real
problems), after "what's this for? I don't think I ever request for this" (this issue was filed by the weekly page he asked for in
#652, not by him). Every round-1 recommendation taken; spec approved.

1. **The one fix: count a task's time only while it is on the queue.** (q1)
2. **A hold is the owner's time.** (q2)
3. **A tracker's clock stops at its spec approval; its tickets carry the time.** (q3)
4. **The weekly issue lists each task's figure for that step and part, largest first.** (q4)

## Interfaces and seams

```python
# dispatcher/weekly.py
def issues(repo, since, gh=None) -> list            # unchanged fields, plus each issue's 'labelEvents':
                                                     # [{'at': iso, 'event': 'labeled'|'unlabeled', 'label': name}] from
                                                     # GET repos/{repo}/issues/{n}/timeline (labeled/unlabeled only)
def _trim(span, since, until) -> dict               # clips the span's own intervals to the week (no proportional scaling)
def problem_text(p, week) -> str                    # each task line: "- <task>: <hours or $>" largest first

# dispatcher/metrics.py
def queue_spans(issue, now) -> dict                 # {'off': [(a, b)], 'held': [(a, b)]} from labelEvents:
                                                     # off = created .. first step: label, and tracker approval .. end;
                                                     # held = needs:owner labeled .. unlabeled
def task_facts(issue, gates, starts=(), now=0.0, trackers=()) -> dict
    # each step visit now also carries its part intervals: {'agent': [...], 'owner': [...], 'machine': [...]}
    # 'off' time is in no part; 'held' is owner; the visit's length = sum of the parts
def biggest(facts, n=3) -> list                     # each row's 'tasks' becomes [(task_id, value)] sorted by value
```

With no `labelEvents` (an old fixture, a failed timeline call) the clock behaves as today: the first step starts at creation.

## Test plan

- `tests/test_dispatch_metrics.py`: fixtures from the real carehub issues (#1054 pre-label time, #1131 hold, #1153 tracker,
  #1149 late label) give machine wait of minutes, the held hours as owner, and no hours outside the queue; the visit's parts add
  up to its counted length.
- `tests/test_dispatch_weekly.py`: `_trim` of a visit starting before the week keeps only the in-week part of each interval;
  `problem_text` lists task figures largest first.
- After merge, `dispatch metrics --since 7d --tasks` run for the week to 6 Dec gives carehub grill machine wait under 1 h.

Verification: no user-level verification run (no screen changes; the weekly page only shows different numbers). No new formal model
in the repo: the checked statechart of the grill clock (`~/tmp/sf-739/model/GrillClock.tla`, Today breaks both rules, proposed
holds) is the design evidence; its two rules become the unit tests above.

## Out of scope

- Changing when held or tracker tasks start or move (the dispatcher's behaviour is right; only the counting was wrong).
- A separate "before the queue" column on the weekly page (q1 option B, rejected).
- Re-filing or closing older weekly issues; the next weekly run uses the new clock.

## Risks

- One extra GitHub call per task in the weekly run (the timeline); the run already takes about 3.5 minutes.
- An issue whose labels were edited by hand reads by its label history, which is the truth of when it was on the queue.
