---
name: ticket
description: "The ticket run (sf#248, sf#251): `durable-run ticket <owner/repo>#<n>` runs it after the owner's `start <n>`, pinned to the software-factory commit it started on. Its first step surveys the work in flight (open PRs and their files, the main checkout's branch and dirty files, worktrees, Pane panes); its next step is one headless agent step, configured per step in libexec/durable-agents.json, whose brief carries the ticket and that survey. The driver refuses any step whose working directory is the main checkout or another open PR's branch."
metadata:
  aip-version: "0.6a1"
---

# The ticket run

Run by `libexec/durable-run ticket`, never by hand: the driver, not an agent, moves from step to step. Each agent step is a fresh
headless agent (Pi first, `claude -p` as the fallback, `DURABLE_AGENT` over both) whose brief is the driver's preamble, the step's
template and the run's handoff data (ticket, branch, head, in-flight survey). Its `agent` block (tool profile, model, minutes) is read
with libexec/durable-agents.json at the run's pinned commit.

```yaml
purpose: >
  Drive one ticket from `start <n>` with code: survey what else is in flight, then brief one fresh headless agent to build it.
trigger_when:
  - The owner's `start <n>` for a ticket on a map.
do_not_use_when:
  - An idea or a bug that has no ticket yet (the idea run comes first).
requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - git
    - gh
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
      - {name: ticket, type: dict, description: "The issue: title, body, url."}
      - {name: inflight, type: dict, description: "{prs, main, worktrees, panes}: what else is going on in the repository."}
    inputs_to: build
  - name: build
    kind: client_task
    description: One fresh agent builds the ticket test-first in the run's worktree, as a watched tab in the ticket's Pane (headless when Pane is unreachable).
    agent: {tools: build, minutes: 60}
    pane: true
    inputs:
      - {name: ticket, type: dict}
      - {name: inflight, type: dict}
    template: assets/build.md
    outputs:
      - {name: summary, type: string, description: What was built and how it was tested.}
      - {name: head, type: string, description: The commit the build ended on.}
    inputs_to: end
  - name: end
    kind: end
    description: The build's summary and head, for the next step of the ticket run.
    inputs:
      - {name: summary, type: string}
      - {name: head, type: string}
```
