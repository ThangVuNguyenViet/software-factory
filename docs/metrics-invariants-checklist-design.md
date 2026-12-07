# Metrics-invariants checklist in the build brief (sf#628)

The dispatcher's build brief gets a metrics-invariants checklist, added by code only when the issue names metric work, so the implementor writes one test per invariant before the first push instead of hearing about them from the critic. For metric work the design session also lists the invariants, and the test that proves each, in the design doc's test plan. Retro of recsys#18 (PR #22). Owner approved every recommendation on the grill page, 6 Dec 2026 ("accept" on Q1 to Q5). Size: small, one PR in software-factory.

## Terms

- **Metrics invariant**: a rule a count, sum, rate or comparison must hold whatever the data: each event counted once, ids from different sources never collide, an empty group still reported, a date or period checked before it is used. _Avoid_: metrics rule, KPI check.
- **Metric work**: a ticket whose change counts, sums, compares or reports something: orders, money, uplift, holdouts, rates, reports, stats. _Avoid_: analytics feature.
- **Build brief**: the text the dispatcher writes for a ticket's implementor at the build step (`dispatcher/workers.py` `brief()`). _Avoid_: implementor prompt, spec template.

## Why

recsys#18 (PR #22) shipped a decision log, holdouts and `outcome_report`. Its first push (286af5b9) went through two critic rounds (fix commits aeb6eb82 and a4077a72), and every Must-Fix was a measurement invariant: orders and lines double counted across capabilities, decision refs colliding with tenant order numbers, an empty baseline arm dropped, impossible dates accepted, and an answer saying no decisions were logged when one side had people. The build brief has a UI checklist (`DESIGN_BRIEF`) but nothing for metric work, so the implementor found these only after the critic.

## Locked decisions

### Where the checklist lives (Q1)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. A `METRICS_BRIEF` block in the build brief (`dispatcher/workers.py`), next to `DESIGN_BRIEF`, with a test** | **good** | **good** | **good** | **good** |
| B. A `metrics-checks.md` branch in the implement skill, like `ui-checks.md` | good | mixed | poor | good |
| C. A dated claim in GOD's wiki | mixed | poor | mixed | good |

**A.** Every dispatcher implementor, on either machine and in every repo, reads the build brief, so one change reaches carehub, recsys and software-factory, and a test pins it. B lost: `~/.agents/skills` is a local git repo with no remote, copied separately on the Mac and on brother-vm, so the copies would drift (pick it if the skill gets one synced copy, or plain `/implement` sessions outside the dispatcher do metric work often). C lost: a wiki claim is advice the implementor may not apply to this ticket. What A gives up: a plain `/implement` session outside the dispatcher does not get the checklist.

### When a build brief carries it (Q2)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Only when the issue's title or body names metric work, decided by code, tested on recsys#18's text** | **good** | **mixed** | **mixed** | **good** |
| B. On every build brief, phrased conditionally | mixed | good | good | mixed |
| C. Only when the design doc's test plan has an invariants section | good | mixed | poor | good |

**A.** Code decides from a fact on the issue, as the UI checklist is decided from the PR's files. Weakest axis is risk: a ticket that uses none of the words gets no checklist, and the critic still catches what slips. B lost on noise (pick it if a keyword miss would ship a money bug). C lost because a ticket filed straight to build would get nothing.

## Routine choices

- **Q3, the design doc names the invariants**: yes. For metric work the design doc's test plan lists each invariant and the test that proves it, and the grill brief and batch-grill-me's step 4 say so. Two of the five findings (an empty arm, a one-sided answer) were design calls the owner should make on the grill page, not the critic after a push.
- **Q4, the checklist**: the five recsys#18 findings, one test each before the first push:
  1. Count each event once: dedupe per event, and per capability or source when the same order can reach several.
  2. Namespace ids per source: an id you mint never equals a tenant's or another source's id.
  3. Empty groups still count: an arm, side or period with zero rows is reported as zero, never dropped.
  4. Validate dates and periods: impossible dates refused, a period read from its own first day.
  5. The answer names each side: "no data" only when every side is empty.
  Money in integer minor units and time-zone day boundaries were left off: sound, but no finding rests on them yet; add them when one does.
- **Q5, existing metric code**: no audit now of carehub (`services/carehub-inbox/src/history-eval`: `report.ts`, `compare.ts`) or the dispatcher stats (`gate.stats`, `route.stats`). New tickets in those repos get the checklist; a wrong number seen later becomes its own bug ticket.

## Verified facts

- `dispatcher/workers.py` `brief()` adds `DESIGN_BRIEF` for `build` and `grill` and `REVIEW_PAGE_BRIEF` for `build`; `IMPLEMENTOR_BRIEF` names no checklist. `_message()` (the warm-thread message for a build) adds `REVIEW_PAGE_BRIEF + DESIGN_BRIEF` once.
- `Task` (`dispatcher/ledger.py`) carries `title` and `body`.
- `~/.agents/skills/implement` has `ui-checks.md` and nothing for metrics; `~/.agents/skills` has no git remote.

## Interfaces and seams

```python
# dispatcher/workers.py
METRIC_WORDS: tuple[str, ...]  # count, counts, orders, money, revenue, uplift, holdout, experiment, a/b, rate, conversion, report, stats, metric(s)

def is_metric_work(task: Task) -> bool:
    """True when the issue's title or body names metric work (word match, case-insensitive)."""

METRICS_BRIEF: str  # the five invariants above, "one test per invariant before the first push",
                    # and "list them under Invariants in the PR description" for the critic

def brief(task, role, step, ...) -> str:
    # adds METRICS_BRIEF when role == 'build' and is_metric_work(task)

def _message(task, step, role) -> str:
    # a warm build message adds METRICS_BRIEF once, on the same condition
```

The grill side is text: `PRIMARY_BRIEF` and `skills/batch-grill-me/SKILL.md` step 4 say that for metric work the design doc's test plan lists each invariant and its test.

## Test plan

- `is_metric_work` is true on recsys#18's title and body (fixture copied from the issue) and false on a UI-only and a dispatcher-plumbing issue from this repo.
- The build brief for a metric task contains each of the five invariants; for a non-metric task it contains none.
- A grill or retro brief never carries `METRICS_BRIEF`.
- A warm build message for a metric task carries it once (not again when `build` was already sent).
- The grill brief tells the design session to list invariants in the test plan for metric work.
- `python3 tests/run_all.py` green.

## Out of scope

- The implement skill in `~/.agents/skills` (no remote; not changed).
- An audit of existing metric code in carehub or the dispatcher.
- Any gate: the checklist is advisory, like every check since 2026-12-03; nothing refuses a PR without invariant tests.
- Money-unit and time-zone invariants.

## Risks

- Keyword miss: metric work worded without any listed word gets no checklist. The critic remains the backstop.
- Keyword noise: a ticket mentioning "report" in another sense gets one extra paragraph.

## Deferred

None.

## Open threads

None.
