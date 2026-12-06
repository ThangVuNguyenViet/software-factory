# The judge's labels and outliers on the weekly page and in `dispatch metrics` (#679)

The sampled judge (#660, PR #680) gives about one merged task in five two labels, efficiency and spec fit, kept in
`<state>/judge.jsonl`; `dispatch judge-summary` counts them per repo. The weekly page (#652, PR #663) and `dispatch metrics` do not read
that file yet. This change shows the judge's label counts per repo on both, and lists the judge's outliers (a task labelled wasteful or
off-spec) on the page under the week's three biggest problems. Visual: `docs/judge-on-weekly-page-visual.html` (the #663 page with
sample data and the two new parts).

Approved by the owner on the grill page, 6 Dec 2026: accepted the recommendation on every question (outliers: A; labels per repo: A)
and "Approve spec".

## Terms

- **Judge**: the sampled grader of #660, a Sonnet worker that reads a merged task's session transcript, spec and diff and records two
  labels. Avoid: scorer, critic (the critic reviews a PR head before merge; the judge grades after merge).
- **Label**: one of `efficient | some-waste | wasteful` (efficiency) or `fit | partial | off-spec` (spec fit). Avoid: score, grade.
- **Outlier**: a judged task with at least one label at its worst value (wasteful, off-spec). Avoid: failure, bad task.
- **Biggest problems**: the weekly page's three largest shares of the week's time or money (`metrics.biggest`), each filed as a
  step:grill issue. Avoid: top issues.

## Why

The owner, 6 Dec 2026 (#652 round 2): "borrow Warp's four numbers, the sampled LLM judge, replay benchmarks and circuit breakers; skip
vanity numbers." The judge's labels only help if the owner sees them where he reads the week; today they sit in a file only
`dispatch judge-summary` prints.

## Locked decisions

### 1. Outliers sit under the three biggest problems, outside the ranking, and are not filed

| Option | User experience | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Own cards under the three, not ranked, not filed (a retro already runs on each)** | good | good | good | good |
| B. Ranked with the time and money problems, filed as step:grill | mixed | poor | poor | mixed |
| C. A section at the bottom of the page | poor | good | good | good |

**A.** An outlier is one task, a problem is a share of the week, so ranking them together compares unlike things. #660 already starts a
retro on every outlier, so filing it again as a step:grill issue would open a second design task on the same thing. B loses on
correctness (unlike units) and risk (duplicate tasks). C hides the cards below the tables, away from the problems the owner acts on.

## Routine choices

- 2. The labels per repo get their own table, "What the judge said" (repo, judged, efficiency counts, spec fit counts), after the
  per-repo table, rather than two more columns in a table that already scrolls.
- 3. `dispatch metrics` prints the judge's summary as a top-level `judge` key (the output of `judge.summary` over the same `--since`
  window), beside `table` and `problems`; per-repo rows are not changed, because a task judged on Monday that merged on Sunday would
  have a judge count and no table row.
- Each outlier card names the task (linked), the worst label(s) with the judge's one-line reason, and "A retro runs on this task; it is
  not filed again here."
- A week with no judged task shows neither the table nor the outlier cards (owner rule: never show missing data).
- The window is the page's week; a judge row counts by its `at` time; the newest labels of a task win (as `judge.summary` does).

## Interfaces and seams

```python
# dispatcher/weekly.py
def gather(config, state, now, gh=None, small_max=150, window=WEEK) -> dict:
    ...  # adds: 'judge': judge.summary(state, window)  (the dict judge-summary prints, keyed by repo)

def render(data: dict, problems: list) -> str:
    ...  # reads data.get('judge') or {}: outlier cards after the three problem cards; "What the judge said" table after "Per repo"
         # both left out when no repo has a judged task

# bin/dispatch  (metrics command)
#   out['judge'] = judge.summary(Path(args.state), gate.parse_since(args.since))
```

`metrics.biggest` and `weekly.file_problems` do not change: outliers never enter the ranking or the filing.

## Test plan

Tests in `tests/test_dispatch_weekly.py` (and `tests/test_dispatch_metrics.py` for the command):

- render with a judge summary that has one outlier: the page has the outlier card with the task link, its worst label and reason, after
  the three problem cards; the three problem cards are unchanged; `file_problems` is never called for it.
- render with judge rows and no outlier: the "What the judge said" table, no outlier heading.
- render with no judge data: neither the table nor the outlier heading appears.
- gather reads `<state>/judge.jsonl` through `judge.summary` with the page's window (a row older than the week is left out).
- `dispatch metrics --since 7d` JSON has a `judge` key equal to `judge.summary` for that window.

Verification: no user-level verification run (the page is built by plain code and checked by the render tests above; `ship.json`
`ui.globs` is empty, so it is not a UI PR) and no formal model (no new states or retries: the outlier-to-retro flow is #660's).

## Order of work

Builds on #663 (PR #663) and #660 (PR #680); both are open. The implementor starts from main after both merge; one small PR.

## Out of scope

- Changing the judge, its labels, its sample rate or the retro it starts (#660).
- Filing outliers as issues, or counting them in the three biggest problems.
- Trends across weeks.

## Risks

- Few judged tasks per week (one in five merges): counts are small, so the table shows counts, never percentages.

## Deferred

None.

## Open threads

None.
