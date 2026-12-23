---
name: features-used
kind: responsibility
---

# Every feature was used in the real app since it last changed

### Goal

For each row of CareHub's `docs/PROGRESS.md`, somebody who did not build it has reached the seller's goal in the running app since the code behind that row last changed, or the row is on the list of what to use next.

### Requires

- `carehub`: a checkout of `main` with its full history
- `state`: a folder outside every repository, which keeps `features-used.json` between runs
- `runs`: the folders where testers leave their notes and pictures

### Maintains

One entry per row, in `state/features-used.json`.

- `row`, `name`: as in `docs/PROGRESS.md`
- `paths`: the files whose change can break the row; a path that no longer exists is found again or dropped
- `used`: the commit of the app a tester last used; empty when there is none
- `goal`: `proven`, `worked`, `partly`, `broken` or `not tried`
- `tester`, `evidence`: who used it, and the file or picture that shows the goal reached
- `changed`: how many of those files differ between `used` and `main`
- `verdict`: `used`, `changed since`, `goal not reached` or `never used`

`changed`, `used` and `verdict` are material. The time of the run is not.

Postconditions:

- every row of `docs/PROGRESS.md` has exactly one entry
- the verdict is `used` only when the goal was reached and `changed` is 0
- the evidence of a `used` row opens, and shows the goal reached and not only a screen
- a script, a unit test or a recorded AI answer is never evidence of use
- the tester did not write the change

### Continuity

- input-driven: a new commit on `main`

### Invariants

- A real buyer is never written to.
- Tokens go to what changed: a row whose verdict is `used` is not opened.
- A row a tester could not reach stays on the list with the reason. It is never counted as used.

### Execution

```prose
let rows = call read-rows
  carehub: carehub
  state: state
let stale = rows whose verdict is not used
let next = the three stale rows that matter most to a new seller, setup before replies before the rest
for each row in next:
  let seen = call use-it
    row: row
  keep seen in state, also when the goal was not reached
return the counts per verdict, what broke, and the next three rows
```

## read-rows

### Parameters

- `carehub`: the checkout
- `state`: the folder with the last run's file

### Returns

- `rows`: the maintained entries, after `scripts/features_changed.py` has filled in `changed` and `verdict`

### Strategies

- When `paths` is empty, start from the row's file in `docs/handoff/` and its journey in `docs/user-journeys.md`.

## use-it

### Parameters

- `row`: one entry

### Returns

- `used` for the row, or what stopped the tester and the picture of it

### Skills

- the `verify` skill of the CareHub repository

### Shape

- self: open the app, be the seller, look at every picture
- prohibited: mending the code, or giving a verdict on one's own change
