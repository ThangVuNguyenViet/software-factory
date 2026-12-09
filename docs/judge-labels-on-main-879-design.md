# The judge's labels per repo on the weekly page and in `dispatch metrics`, built on main (#879)

The sampled judge (#660) gives about one merged task in five two labels, efficiency and spec fit, kept in `<state>/judge.jsonl`
(6 tasks judged so far, all in software-factory). The weekly page and `dispatch metrics` do not read that file on main. #679 designed
and built the change (spec: `docs/judge-on-weekly-page-design.md`, approved by the owner 6 Dec 2026), but its PR #688 merged into
PR #663's branch, and #663 drifted (it carried the whole #652 metrics layer, which reached main another way). This task lands only
the judge part on main as one small PR and closes #663. Visual: `docs/judge-on-weekly-page-visual.html` (the page with the two new
parts, approved on #679); Today: the data flow where the labels stop at `judge-summary`.

The owner, 8 Dec 2026 (drift decisions page, decision 4): "rescope the drifted PR sf#663 to this; the metrics layer of sf#652 is
already on main, so build only the judge part on main as a small PR, and close sf#663."

## Terms

- **Judge**: the sampled grader of #660, a worker that reads a merged task's session transcript, spec and diff and records two
  labels. Avoid: scorer, critic (the critic reviews a PR head before merge; the judge grades after merge).
- **Label**: one of `efficient | some-waste | wasteful` (efficiency) or `fit | partial | off-spec` (spec fit). Avoid: score, grade.
- **Outlier**: a judged task with at least one label at its worst value (wasteful, off-spec). Avoid: failure, bad task.
- **Biggest problems**: the weekly page's three largest shares of the week's time or money (`metrics.biggest`), each filed as a
  step:grill issue. Avoid: top issues.

## Locked decisions

Carried from #679 (owner, 6 Dec 2026, "Approve spec", every recommendation accepted):

1. Outliers get their own cards right under the week's three biggest problems, not ranked against them and not filed again (a retro
   already runs on each).
2. Labels per repo show as counts in their own table, "What the judge said" (repo, judged, efficiency counts, spec fit counts), after
   the per-repo table.
3. `dispatch metrics` prints the judge's summary as a top-level `judge` key over the same `--since` window; per-repo rows unchanged.
4. A week with no judged task shows neither the table nor the outlier cards.

Decided on this grill (owner, 8 Dec 2026, grill page: accepted both recommendations and "Approve spec"):

5. How it is built: the two #679 commits from PR #663's branch (`bb59cfa2`, `71fe5122`), taken onto a fresh branch from main, and
   nothing else from that branch (owner rule, 8 Dec: a task built on open PRs never merges their branches into its own).
6. Repos with no judged task in the window: the page lists only repos with a judged task; the `dispatch metrics` JSON lists every
   repo in `dispatcher.yaml` with zeros (sf#628: empty groups reported as zero).

## Interfaces and seams

```python
# dispatcher/judge.py
def summary(state: Path, since_seconds: float = 7 * 86400, now: Optional[float] = None, repos: Iterable[str] = ()) -> dict:
    ...  # rows with now - since <= at <= now; the newest labels of a task win; every repo in `repos` present, zeros when unjudged

# dispatcher/weekly.py
def gather(config, state, now, gh=None, small_max=150, window=WEEK, spend_read=None) -> dict:
    ...  # adds 'judge': judge.summary(state, window, now, config.repos) and 'judge_sample': config.judge_sample

def judge_parts(summary: dict, sample: int = 0) -> tuple[str, str]:
    ...  # (outlier cards html, "What the judge said" table html); repos with judged == 0 are left off the page; both '' when none

# bin/dispatch metrics: unchanged code path; its JSON gains the 'judge' key through weekly.gather.
# gather's unreadable-repo line goes to stderr so `dispatch metrics` stdout stays JSON.
```

`metrics.biggest` and `weekly.file_problems` do not change: outliers never enter the ranking or the filing.

## Test plan

In `tests/test_dispatch_weekly.py` (the four #679 tests come with the commits) plus the metrics invariants (sf#628):

- An outlier gets its own card after the three problem cards; the problems are unchanged; `file_problems` never sees it (#679).
- Labels per repo without an outlier: the table, no outlier heading (#679).
- No judged task: neither the table nor the outlier heading (#679).
- `gather` reads `judge.jsonl` for its window; a row older than the week is left out (#679).
- `dispatch metrics --since 7d` JSON has `judge` equal to `judge.summary` for that window (#679, `MetricsCommand`).
- Each event counted once: a task judged twice in the window counts once, with its newest labels.
- Ids namespaced per source: `a/b#7` and `c/d#7` count in their own repos.
- Empty groups reported as zero: a configured repo with no judged task is in the JSON with `judged: 0` and every label at 0, and is
  not on the page.
- Dates and periods validated: a row with an unreadable `at`, and a row after `now`, are left out; `--since` goes through
  `gate.parse_since` as today.
- The answer naming each side: not applicable (the section compares nothing).

Verification: no user-level verification run (the page is built by plain code and checked by the render tests; `ship.json`
`ui.globs` is empty, so it is not a UI PR) and no formal model (no new states or retries: the outlier-to-retro flow is #660's).

## Size and order

Small: about 50 lines of code and 120 of tests in four files, one PR built in one session from main. When it merges, PR #663 is
closed with a comment naming the PR that landed its #679 part.

## Constraints

- Outliers are never filed as issues and never ranked among the three biggest problems (owner, 6 Dec 2026, #679: "Approve spec",
  outliers A).
- A week with no judged task shows neither the judge table nor the outlier cards (owner, 6 Dec 2026, #679: "Approve spec").
- Only judge rows inside the window count (the page's week, or `--since`), by the row's own time (owner, 6 Dec 2026, #679:
  "Approve spec").
- The table shows counts, never percentages, because few tasks are judged each week (owner, 6 Dec 2026, #679: "Approve spec").
- Nothing from PR #663's branch comes in beyond its two #679 commits (owner, 8 Dec 2026: "build only the judge part on main as a
  small PR, and close sf#663").

## Out of scope

- Changing the judge, its labels, its sample rate or the retro it starts (#660).
- Trends across weeks.

## Risks

- Few judged tasks per week (one in five merges): counts stay small, so the page shows counts only.

## Deferred

None.

## Open threads

None.
