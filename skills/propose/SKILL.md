---
name: propose
description: When nothing is queued, propose the next idea for a product as a graph of steps. Scripts look up the effort's map, earlier research and the owner's past answers, and file the tickets; the agent picks the idea, grills the owner, researches what is missing and writes the explainer.
metadata:
  aip-version: "0.6a1"
---

# AIP runtime — format 0.6a1

You are executing an Agent Instruction Protocol (AIP) procedure: the fenced YAML block in this skill's `SKILL.md`. AIP is a protocol for cheaply, quickly, and accurately executing multi-step tasks as a graph of typed steps. You drive the run and execute every step yourself, following the semantics below.

Critical terminology:

- **Client**: you, the agent running this procedure; the `client_task` step kind is named for it. You supply each step's input, run its script, answer its questions by your own judgment, perform its task, follow its router, and make the final call at every step.
- **State**: the one JSON object a run carries. Each step declares the keys it reads as `inputs`; `execution` and `client_task` steps declare the keys they add as `outputs`, and a `decision` adds one key per question.
- **Step kinds**: `execution` runs a script, `decision` asks typed questions about the state, `client_task` hands work to you, `router` branches on a value in the state, `end` declares the procedure's result.

## Execution

The state starts as the start step's `inputs` and flows along `inputs_to`; each step adds its outputs to it. Every key is produced by exactly one step, so keys accumulate and nothing is overwritten. A step runs only if the state holds every key it declares in `inputs`, with the declared types; check that before each step. A step sees only those keys: give it its declared `inputs` and nothing else from the state. You have the final say at every step.

- **`execution`**: before the first one, check that this machine has everything `requires` names (the interpreter at its minimum version, the packages, the tools); if anything is missing, stop and name all of it. Run `script` from its folder, launched with the step's `command` when it has one and `python <script>` otherwise, with one JSON object on stdin, `{"state": <the step's inputs>, "assets": {<file stem>: <content>}, "expects": <the next step's inputs>}`. The script writes one JSON object to stdout holding exactly the step's `outputs`; add them to the state. A non-zero exit, or output missing a declared key, fails the step: stop there and report it rather than doing the step by hand.
- **`decision`**: answer each question from the step's inputs, and from the run so far only when the step sets `history: true`. Each answer collapses to one value under its question name and is added to the state: a noul to `true`/`false`, a choice to its label, a score to its level number. `thresholds` name the questions where an uncertain answer matters most; when your answer to one is a close call, reconsider it before continuing.
- **`client_task`**: render `template` with `{key}` from the step's inputs, `{assets[stem]}` for its assets, and `{meta.name}` for the skill name. Perform the task, loading `references` if their descriptions apply, and produce the step's `outputs`; add them to the state.
- **`router`**: read the state's `branch_on` key and continue at `branches[value]`. A value with no branch is an error.
- **`end`**: the state must hold `end`'s `inputs`. Those keys are the procedure's result.

```yaml
purpose: >
  When nothing is queued, propose the next idea for a product and file it as tickets, without asking the owner anything twice. Scripts
  read the effort's map and its frontier in one call, find earlier research, memory, closed issues and the owner's past grill answers,
  save each new grill round, and file the tickets with their labels, map and blockers. The agent spends tokens only on picking the
  idea, the grill, the missing research, the explainer and the ticket text; the owner is asked twice at most: the grill and the verdict.

trigger_when:
  - The ticket loop found nothing queued and asks for a proposal.
  - The owner asks what the product should do next.

do_not_use_when:
  - A ticket is already on the effort's frontier; work on it instead.
  - The idea is a bug fix, a data change or a chore with nothing new for people to use; file it as one ticket with bin/sdlc file-tickets.

requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - gh
    - uv

steps:
  - name: prepare
    kind: execution
    description: Open the run's folder and read the map's destination, notes and frontier in one call.
    inputs:
      - name: signal
        type: string
        description: What points at a new idea - a product signal, an open owner decision or a failing metric - with links.
      - name: map
        type: string
        description: The effort's map issue (13, owner/repo#13 or its URL), or empty when there is none.
    script: scripts/prepare.py
    timeout: 120
    outputs:
      - name: folder
        type: string
        description: The run's folder, where each step writes its file.
      - name: frontier
        type: object
        description: The map's destination, notes, sections and frontier (bin/sdlc wayfinder-frontier).
    inputs_to: relevant

  - name: relevant
    kind: decision
    description: Decide whether anything is worth proposing now.
    inputs:
      - name: signal
        type: string
      - name: frontier
        type: object
    questions:
      worth_proposing:
        type: noul
        instructions: >
          Does the signal point at something the product, an open decision of the owner (the map's "not yet specified" or "fog"
          section) or a failing metric needs, and is the map's frontier empty?
        criteria:
          "true": The signal names a real need, an open owner decision or a failing metric, and no ticket is waiting on the frontier.
          "false": >
            A ticket is already on the frontier, or the signal only suggests scope nobody asked for, or it names nothing concrete.
    thresholds:
      worth_proposing: 0.2
    inputs_to: by-relevance

  - name: by-relevance
    kind: router
    description: Only a signal worth an idea goes on; otherwise the run reports that nothing was proposed.
    branch_on: worth_proposing
    branches:
      "true": pick
      "false": report

  - name: pick
    kind: client_task
    description: Pick the one idea the signal and the map point at, and the questions only the owner can answer.
    inputs:
      - name: signal
        type: string
      - name: frontier
        type: object
      - name: folder
        type: string
    template: assets/pick.md
    outputs:
      - name: idea
        type: string
        description: The idea in one plain sentence.
      - name: effort
        type: string
        description: The effort's folder name under docs/wayfinder/, such as production-night-watch.
      - name: terms
        type: string
        description: Space-separated search words for earlier research.
      - name: questions
        type: list[*]
        description: The open questions for the owner, each a string.
    inputs_to: prior

  - name: prior
    kind: execution
    description: Find earlier research, memory, closed issues and the owner's past grill answers about the idea.
    inputs:
      - name: terms
        type: string
      - name: folder
        type: string
    script: scripts/prior.py
    timeout: 120
    outputs:
      - name: prior
        type: object
        description: Ranked hits from bin/sdlc find-prior-research.
    inputs_to: grill

  - name: grill
    kind: client_task
    description: Ask the owner only the questions nothing on record answers, and wait for their answers.
    inputs:
      - name: idea
        type: string
      - name: questions
        type: list[*]
      - name: prior
        type: object
    template: assets/grill.md
    outputs:
      - name: answers
        type: list[*]
        description: Each answered question as {question, answer}, new answers only.
    inputs_to: log-grill

  - name: log-grill
    kind: execution
    description: Save the round's answers in the effort's assets, where find-prior-research reads them next time.
    inputs:
      - name: effort
        type: string
      - name: idea
        type: string
      - name: answers
        type: list[*]
    script: scripts/log_grill.py
    outputs:
      - name: grill_log
        type: string
        description: The effort's grill-log.jsonl.
    inputs_to: flows

  - name: flows
    kind: client_task
    description: >
      Offer the optional flow-promises check when the idea has several actors or async events (more than one person, a queue, a
      webhook, a timer, a machine that sleeps), and check in its seed folder under docs/flows/<flow>/; skip it otherwise.
    inputs:
      - name: idea
        type: string
      - name: effort
        type: string
      - name: grill_log
        type: string
    template: assets/flows.md
    outputs:
      - name: flow
        type: string
        description: The seed folder (docs/flows/<flow>), or "skipped:" and the reason.
    inputs_to: research

  - name: research
    kind: client_task
    description: Research only what neither the record nor the owner's answers settle, and save it as one file.
    inputs:
      - name: idea
        type: string
      - name: effort
        type: string
      - name: prior
        type: object
      - name: answers
        type: list[*]
    template: assets/research.md
    outputs:
      - name: research_file
        type: string
        description: The research .md written under the effort's assets, or empty when nothing was missing.
    inputs_to: explain

  - name: explain
    kind: client_task
    description: Draw the idea explainer through the domain-explainer procedure, or say why this idea needs none.
    inputs:
      - name: idea
        type: string
      - name: effort
        type: string
      - name: research_file
        type: string
      - name: grill_log
        type: string
      - name: folder
        type: string
    template: assets/explain.md
    outputs:
      - name: explainer
        type: string
        description: The explainer page's file, or "skipped:" and the reason.
    inputs_to: verdict

  - name: verdict
    kind: client_task
    description: Publish the explainer and wait for the owner's verdict; apply at most two rounds of changes.
    inputs:
      - name: idea
        type: string
      - name: explainer
        type: string
    template: assets/verdict.md
    outputs:
      - name: approved
        type: string
        description: ship or drop.
      - name: explainer_url
        type: string
        description: The published page's link, or empty.
    inputs_to: by-verdict

  - name: by-verdict
    kind: router
    description: An approved idea is written as tickets; a dropped one files nothing.
    branch_on: approved
    branches:
      ship: write-tickets
      drop: report

  - name: write-tickets
    kind: client_task
    description: Write the tickets file - titles, bodies, types and blockers - for bin/sdlc file-tickets.
    inputs:
      - name: idea
        type: string
      - name: map
        type: string
      - name: frontier
        type: object
      - name: answers
        type: list[*]
      - name: research_file
        type: string
      - name: explainer_url
        type: string
      - name: flow
        type: string
      - name: folder
        type: string
    template: assets/tickets.md
    references:
      - path: references/issue-tracker.md
        description: How tickets, maps, sub-issues and blockers are kept in GitHub.
    outputs:
      - name: tickets
        type: string
        description: The tickets.yaml written.
    inputs_to: file

  - name: file
    kind: execution
    description: File the tickets with labels, as sub-issues of the map, with their blockers; a re-run files nothing new.
    inputs:
      - name: tickets
        type: string
      - name: folder
        type: string
    script: scripts/file.py
    timeout: 300
    outputs:
      - name: filed
        type: object
        description: Each ticket's number and link, and whether it was created now.
    inputs_to: report

  - name: report
    kind: execution
    description: Say what the run proposed - every branch ends here.
    inputs:
      - name: folder
        type: string
    script: scripts/report.py
    outputs:
      - name: proposed
        type: list[*]
        description: The links of the filed tickets, or empty.
      - name: outcome
        type: string
        description: filed, dropped or nothing-to-propose.
    inputs_to: end

  - name: end
    kind: end
    description: The run's folder holds each step's file; proposed lists the tickets filed.
    inputs:
      - name: proposed
        type: list[*]
      - name: outcome
        type: string

anti_patterns:
  - Asking the owner a question that find-prior-research shows they already answered.
  - Inventing scope the product, an open owner decision or a failing metric does not point at.
  - Filing tickets by hand with gh, or before the owner said ship to the explainer.
  - Writing the explainer's HTML; the domain-explainer procedure draws it from JSON.
  - Writing the grill answers anywhere but through the log-grill step.
  - Running flow-promises on a one-person flow, or writing a promise into the model before the owner picked it.
```
