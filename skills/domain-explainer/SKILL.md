---
name: domain-explainer
description: Explain a domain, a use case or a new feature to the owner as one page (actors, today's workflow, before and after, one worked example, a clickable screen per actor, questions for the expert, the pitch). The agent writes the content as JSON; scripts check it and draw the page.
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
  Explain a client's domain or use case, or a new feature, to the owner as one page they can learn from, question the client's experts
  with and pitch from. The agent spends tokens only on the content, written as JSON; scripts check it against the checks before
  posting and draw the page, its swimlane graph and its clickable screens, the same way every time.

trigger_when:
  - The owner needs to understand a client domain or use case (a BeyondPilot case, KFC, CareHub).
  - A brainstorm or ticket has a new idea or feature that people will use, before its tickets are written.
  - The owner asked for changes to an explainer page.

do_not_use_when:
  - A quick answer in a thread will do; draw one inline card instead.
  - The work is a bug fix, a data change or a chore.

requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - node

steps:
  - name: prepare
    kind: execution
    description: Choose the folder the explainer lives in.
    inputs:
      - name: case
        type: string
        description: The explainer's short name, such as sc-4.
      - name: brief
        type: string
        description: What to explain, with links to the primary source.
    script: scripts/prepare.py
    outputs:
      - name: folder
        type: string
        description: The folder that holds explainer.json and the page.
    inputs_to: write

  - name: write
    kind: client_task
    description: Read the source and write the explainer as JSON.
    inputs:
      - name: case
        type: string
      - name: brief
        type: string
      - name: folder
        type: string
    template: assets/write.md
    outputs:
      - name: explainer
        type: string
        description: The explainer.json written.
    inputs_to: check

  - name: check
    kind: execution
    description: Check the JSON's shape and the checks before posting. On a problem, fix the JSON and resume the run.
    inputs:
      - name: explainer
        type: string
    script: scripts/check.py
    outputs:
      - name: checked
        type: string
        description: The JSON that passed.
    inputs_to: render

  - name: render
    kind: execution
    description: Draw the page, its graph and its screens from the JSON.
    inputs:
      - name: checked
        type: string
    script: scripts/render.py
    outputs:
      - name: page
        type: string
        description: The page's file.
    inputs_to: publish

  - name: publish
    kind: client_task
    description: Publish the page and wait for the owner's verdict.
    inputs:
      - name: page
        type: string
    template: assets/publish.md
    outputs:
      - name: reply
        type: string
        description: The owner's answer, word for word.
    inputs_to: verdict

  - name: verdict
    kind: decision
    description: Read the owner's answer as ship, changes or not a verdict.
    inputs:
      - name: reply
        type: string
    questions:
      verdict:
        type: choice
        instructions: The owner was shown an explainer page and asked to reply ship or changes. What does this reply decide about the page?
        criteria:
          ship: "Accepts the page as it is."
          changes: Asks for something on the page to change, or rejects it.
          unclear: "Not an answer about this page: another request, a question, a complaint or anything else."
    thresholds:
      verdict: 0.9
    inputs_to: by-verdict

  - name: by-verdict
    kind: router
    description: Finish on ship or changes; wait again on anything else.
    branch_on: verdict
    branches:
      ship: end
      changes: end
      unclear: publish

  - name: end
    kind: end
    description: The folder holds explainer.json and the page built from it. On changes, the reply holds the owner's notes.
    inputs:
      - name: page
        type: string
      - name: verdict
        type: string
      - name: reply
        type: string

anti_patterns:
  - Writing or editing the page's HTML or SVG; change the JSON and run the procedure again.
  - Typing ❓ by hand, or an assumption with no question that would settle it.
  - Labelling a plain-code step AI.
  - A new worked example in each block instead of one threaded through all of them.
  - Writing a .md, .mmd or .png copy of the page.
```
