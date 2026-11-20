---
name: ticket
description: "The ticket run (sf#248, sf#251, sf#254): `durable-run ticket <owner/repo>#<n>` runs it after the owner's `start <n>`, pinned to the software-factory commit it started on, and `bin/ship handoff` runs it for a branch a builder finished in its own tab. One run is one ship round: survey the work in flight, build test-first, preflight, then scripts run the gate, the captures and the page while fresh headless reviewers (read-only tools plus node) write the review, the graphs and the UI review. The owner's changes start a new run."
metadata:
  aip-version: "0.6a1"
---

# The ticket run

Run by `libexec/durable-run ticket`, never by hand: the driver, not an agent, moves from step to step. Each agent step is a fresh
headless agent (Pi first, `claude -p` as the fallback, `DURABLE_AGENT` over both) whose brief is the driver's preamble, the step's
template and the run's handoff data (ticket, branch, head, in-flight survey). Its `agent` block (tool profile, model, minutes) is read
with libexec/durable-agents.json at the run's pinned commit. A reviewer's block sets `detached`: it runs in a throwaway checkout of the
head, so nothing it does reaches the branch.

One run is one round (owner, 2026-11-18). It ends at the review page (`reviewed`), or at the first thing that stops a round
(`gate-failed`, `ui-fix`); nothing loops back. The owner's changes, committed, start the next run on the new head. Scripts do the
deterministic part (preflight, diff, gate, captures, page, publish) and spend no agent tokens.

```yaml
purpose: >
  Drive one ticket from `start <n>` to the owner's review page in one round: survey what else is in flight, build test-first,
  preflight, gate, capture, have fresh reviewers write the review, graphs and UI review, and build and publish the page.
trigger_when:
  - The owner's `start <n>` for a ticket on a map.
  - "`bin/ship handoff`: a builder finished the ticket in its own tab and passed the preflight."
do_not_use_when:
  - An idea or a bug that has no ticket yet (the idea run comes first).
requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - git
    - gh
    - node
steps:
  - name: survey
    kind: execution
    description: List the work in flight with gh, git and runpane, for the run state and every brief.
    inputs:
      - {name: repo, type: string, description: The ticket's repository, owner/name.}
      - {name: number, type: integer, description: The ticket's issue number.}
      - {name: checkout, type: string, description: The project's main checkout, which no step may touch.}
    script: scripts/survey.py
    timeout: 120
    outputs:
      - {name: ticket, type: dict, description: "The issue: title, body, url, labels."}
      - {name: inflight, type: dict, description: "{prs, main, worktrees, panes}: what else is going on in the repository."}
    inputs_to: method
  - name: method
    kind: execution
    description: The skill text the build follows, tdd for a feature and diagnosing-bugs first for a bug, read from this pinned commit.
    inputs:
      - {name: ticket, type: dict}
    script: scripts/method.py
    assets: [assets/tdd.md, assets/diagnosing-bugs.md]
    timeout: 30
    outputs:
      - {name: method, type: string, description: The skill text the build brief embeds.}
    inputs_to: build
  - name: build
    kind: client_task
    description: One fresh agent builds the ticket test-first in the run's worktree and passes the preflight before it answers.
    agent: {tools: build, minutes: 60}
    inputs:
      - {name: ticket, type: dict}
      - {name: inflight, type: dict}
      - {name: method, type: string}
    template: assets/build.md
    outputs:
      - {name: summary, type: string, description: What was built and how it was tested.}
      - {name: head, type: string, description: The commit the build ended on.}
    inputs_to: preflight
  - name: preflight
    kind: execution
    description: "`ship preflight` in seconds: a clean tree, commits naming the ticket, the static gate. A failure pauses the run for the builder's tab; nothing ships."
    inputs:
      - {name: ticket, type: dict}
      - {name: head, type: string}
    script: scripts/preflight.py
    timeout: 900
    outputs:
      - {name: preflight, type: string, description: What the preflight checked.}
    inputs_to: diff
  - name: diff
    kind: execution
    description: The round's report folder, the diff, its stat and commits, and handoff.json for the reviewers.
    inputs:
      - {name: ticket, type: dict}
      - {name: summary, type: string}
      - {name: head, type: string}
    script: scripts/diff.py
    timeout: 120
    outputs:
      - {name: report, type: string, description: The round's report folder.}
      - {name: diff, type: string, description: The diff's stat and commits.}
    inputs_to: gate
  - name: gate
    kind: execution
    description: The project's full gate (`ship gate`); under ship.json gateMode train the head waits for the train, which posts local/gate.
    inputs:
      - {name: report, type: string}
    script: scripts/gate.py
    timeout: 7200
    outputs:
      - {name: gate_result, type: string, description: passed, failed, or train.}
    inputs_to: by-gate
  - name: by-gate
    kind: router
    description: A failed gate ends the round; a passed gate or a head waiting for the train goes on to the captures.
    branch_on: gate_result
    branches:
      passed: capture
      train: capture
      failed: close
  - name: capture
    kind: execution
    description: The project's capture command (ship.json ui.capture) when the change touches ship.json ui.globs; before/after pairs in the report.
    inputs:
      - {name: report, type: string}
    script: scripts/capture.py
    timeout: 3600
    outputs:
      - {name: pairs, type: list, description: The captured pair names, or none.}
      - {name: screens, type: string, description: "captured, carried (sf#320) or none, for the router after the graphs."}
      - {name: ui_brief, type: string, description: "review/ui-review-brief.md at this pinned commit and the pairs to open, or empty."}
    inputs_to: review
  - name: review
    kind: client_task
    description: A fresh reviewer that did not build the change reviews it on two axes, standards and spec.
    agent: {tools: review, minutes: 20, detached: true}
    inputs:
      - {name: summary, type: string}
      - {name: diff, type: string}
      - {name: report, type: string}
    template: assets/review.md
    outputs:
      - {name: review, type: string, description: "The review, in Markdown: ## Standards and ## Spec."}
    inputs_to: graphs
  - name: graphs
    kind: client_task
    description: A fresh agent draws what changed behind the screens as Mermaid graphs.
    agent: {tools: review, minutes: 20, detached: true}
    inputs:
      - {name: summary, type: string}
      - {name: diff, type: string}
      - {name: report, type: string}
    template: assets/graphs.md
    outputs:
      - {name: graphs, type: string, description: Mermaid source, one or more diagrams separated by a line holding only ---.}
    inputs_to: by-screens
  - name: by-screens
    kind: router
    description: Captured screens get a UI review before the page; a change with none, or whose shipped screens a main merge left alone (carried, sf#320), goes straight to the page.
    branch_on: screens
    branches:
      none: page
      carried: page
      captured: ui-review
  - name: ui-review
    kind: client_task
    description: A fresh reviewer that did not build the change checks every captured pair against review/ui-review-brief.md.
    agent: {tools: review, minutes: 20, detached: true}
    inputs:
      - {name: summary, type: string}
      - {name: ui_brief, type: string}
    template: assets/ui-review.md
    outputs:
      - {name: ui_review_md, type: string, description: The text of ui-review.md.}
    inputs_to: ui-check
  - name: ui-check
    kind: execution
    description: Writes ui-review.md and checks it with review/ui-review.mjs; its disposition decides whether the page is built.
    inputs:
      - {name: report, type: string}
      - {name: ui_review_md, type: string}
    script: scripts/ui_check.py
    timeout: 60
    outputs:
      - {name: ui_review, type: string, description: "ship, fix or recapture."}
    inputs_to: by-ui-review
  - name: by-ui-review
    kind: router
    description: Only screens the UI reviewer shipped reach the page; fix or recapture ends the round.
    branch_on: ui_review
    branches:
      ship: page
      fix: close
      recapture: close
  - name: page
    kind: execution
    description: Pushes the branch, opens the PR if none, builds the review page and publishes it with the merge command at the top.
    inputs:
      - {name: ticket, type: dict}
      - {name: summary, type: string}
      - {name: report, type: string}
      - {name: review, type: string}
      - {name: graphs, type: string}
      - {name: pairs, type: list}
    script: scripts/page.py
    timeout: 600
    outputs:
      - {name: pr, type: integer, description: The PR's number.}
      - {name: page, type: string, description: The review page.}
      - {name: merge_command, type: string, description: The terminal command that merges the reviewed head.}
    inputs_to: close
  - name: close
    kind: execution
    description: "The round's outcome: reviewed, gate-failed or ui-fix, and what the owner does next."
    inputs:
      - {name: report, type: string}
      - {name: gate_result, type: string}
      - {name: ui_review, type: string}
      - {name: page, type: string}
    script: scripts/close.py
    timeout: 30
    outputs:
      - {name: outcome, type: string, description: "reviewed, gate-failed or ui-fix."}
      - {name: next, type: string, description: What the owner does next.}
    inputs_to: end
  - name: end
    kind: end
    description: The round's outcome, and the page and merge command when it reached the owner.
    inputs:
      - {name: outcome, type: string}
      - {name: next, type: string}
      - {name: summary, type: string}
      - {name: head, type: string}
      - {name: pr, type: integer}
      - {name: page, type: string}
      - {name: merge_command, type: string}
```

The routers send a stopped round (`failed`, `fix`, `recapture`) to `close`, which reads only the keys the round produced, so every key is
produced by one step and the end carries the page only when there is one.
