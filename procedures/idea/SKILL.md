---
name: idea
description: "The idea run (sf#248, sf#253): `durable-run idea <owner/repo>#<n>` runs it when the owner files an issue labelled `idea` or `bug` (the reactor's issues webhook), pinned to the software-factory commit it started on; a second event for the issue attaches to its run. A fresh headless agent researches it by the ui-research procedure, code checks the research folder, the driver posts its own approval card and continues from the answer (a send-back reruns research with the owner's note), then a bug is placed on its map as a sub-issue for `start <n>`, and an idea stops where the explainer comes next (sf#260)."
metadata:
  aip-version: "0.6a1"
---

# The idea run

Run by `libexec/durable-run idea`, never by hand: the driver, not an agent, moves from step to step. The research step is a fresh
headless agent (Pi first, `claude -p` as the fallback, `DURABLE_AGENT` over both) whose brief is the driver's preamble and the step's
template; its `agent` block is read with libexec/durable-agents.json at the run's pinned commit. The run's folder is its own
(`<state>/ideas/<owner>__<repo>-<n>` unless `--workdir` names one), never a project checkout, and the research lands in its
`research/` folder (`UI_RESEARCH_HOME`).

The approval step has a `notify` block: the driver posts that card itself with `runpane notify` and maps the owner's pick to the step's
answer. A typed reply is a note that sends the research back, never an approval. A driver that restarts while the card waits posts it
again (Pane expires a card whose asker died, research-261119-pane-spike-250.md); with Pane down the run waits for
`durable-run answer RUN --input <answer.json>` instead.

```yaml
purpose: >
  Turn an issue the owner filed as an idea or a bug into researched, owner-approved work: research competitors and the state of the art,
  pause for the owner's approval on a card, and place a bug's ticket on its map; an idea goes on to the explainer.
trigger_when:
  - The owner filed or labelled an issue `idea` or `bug`.
do_not_use_when:
  - A ticket already on a map, which `start <n>` runs (procedures/ticket).
requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - gh
steps:
  - name: issue
    kind: execution
    description: Read the issue the owner filed and whether it is a bug or an idea.
    inputs:
      - {name: repo, type: string, description: The issue's repository, owner/name.}
      - {name: number, type: integer, description: The issue's number.}
    script: scripts/issue.py
    timeout: 60
    outputs:
      - {name: issue, type: dict, description: "title, body, url, labels."}
      - {name: kind, type: string, description: "bug when it is labelled bug, else idea."}
    inputs_to: research
  - name: research
    kind: client_task
    description: A fresh headless agent researches the issue by the ui-research procedure, answering the owner's note when sent back.
    agent: {tools: build, minutes: 120}
    inputs:
      - {name: issue, type: dict}
      - {name: kind, type: string}
      - {name: note, type: string}
      - {name: software_factory, type: string}
    template: assets/research.md
    outputs:
      - {name: folder, type: string, description: The topic folder holding research.md.}
      - {name: summary, type: string, description: "What to take and what to avoid, in three sentences at most."}
      - {name: page, type: string, description: "The references page's link, or empty."}
    inputs_to: check
  - name: check
    kind: execution
    description: Code checks the research folder holds crawl.json, walkthrough.json, research.md and references.json with its screenshots.
    inputs:
      - {name: folder, type: string}
    script: scripts/check.py
    timeout: 60
    outputs:
      - {name: references, type: list, description: "Each reference: name, job, url, screenshot (absolute), takeaway, avoid."}
      - {name: research_line, type: string, description: "The ticket's `Research:` line naming research.md, crawl.json and walkthrough.json."}
    inputs_to: approval
  - name: approval
    kind: client_task
    description: The owner approves the research or sends it back with a note, on the driver's own card.
    inputs:
      - {name: issue, type: dict}
      - {name: kind, type: string}
      - {name: summary, type: string}
      - {name: folder, type: string}
      - {name: page, type: string}
      - {name: references, type: list}
    template: assets/approval.md
    notify:
      ui: options
      title: "Approve the research for {issue[title]}?"
      context: "{summary}"
      links:
        - {label: research.md, path: "{folder}/research.md"}
        - {label: references.json, path: "{folder}/references.json"}
        - {label: References page, url: "{page}"}
      choices:
        - label: Approve the research
          detail: The run goes on; a bug is placed on its map.
          recommended: true
          answer: {verdict: approve, note: ""}
        - label: Send it back with a note
          detail: Type what to look at again; fresh research gets your note.
          answer: {verdict: send-back}
      note: note
      reply: {verdict: send-back}
    outputs:
      - {name: verdict, type: string, description: "approve or send-back."}
      - {name: note, type: string, description: "The owner's note for the next research, or empty."}
    inputs_to: decide
  - name: decide
    kind: router
    description: An approved research goes on; one sent back is researched again with the note.
    branch_on: verdict
    branches: {approve: route, send-back: research}
  - name: route
    kind: router
    description: A bug goes to its map; an idea goes to the explainer (sf#260).
    branch_on: kind
    branches: {bug: place, idea: explainer}
  - name: place
    kind: execution
    description: Code places the bug on its map as wayfinder does, labels it for the loop, and links its research on the ticket.
    inputs:
      - {name: repo, type: string}
      - {name: number, type: integer}
      - {name: issue, type: dict}
      - {name: research_line, type: string}
    script: scripts/place.py
    timeout: 120
    outputs:
      - {name: placed, type: dict, description: "{map, number, url}: the map issue the bug is a sub-issue of."}
    inputs_to: placed
  - name: placed
    kind: end
    description: The bug is on its map, startable with `start <n>`.
    inputs:
      - {name: kind, type: string}
      - {name: summary, type: string}
      - {name: placed, type: dict}
  - name: explainer
    kind: end
    description: The research is approved; the use-case explainer comes next (sf#260).
    inputs:
      - {name: kind, type: string}
      - {name: summary, type: string}
      - {name: folder, type: string}
```
