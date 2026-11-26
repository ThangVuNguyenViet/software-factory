---
name: ui-research
description: "Stage 1 of the SDLC, for BIG UI work only (a new UI file, 4 or more UI files, or 150 or more UI lines, ship.json ui.big; a small UI edit skips it), before building such a screen or page: study real products. Crawl every page of each product's site into crawl.json with every visited and unread url and why, screenshot each layout, list the four to six jobs on the screen, try each product for real (the owner signs in) and do every job in every product, with its empty, filled, error and settings screens, into walkthrough.json with a job-by-product comparison, write research.md citing every page read, write the best walked screen per job into references.json in the ui.research folder, and open a references page in Pane, the owner marking each good, bad or neutral on Approvals cards (bin/sdlc reference-verdicts copies them onto the ticket; bin/sdlc-check --gate start refuses a UI ticket until each is judged). bin/ship ui-references refuses UI work until references.json exists."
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
  Research a ticket from what real products ship, reading all of each product rather than its home page, and design a screen from it
  before any of its files are written. Scripts open the research folder, capture each candidate page with headless Chrome, crawl every
  page of each product's site into crawl.json (every visited url, every url not read with its reason) with one screenshot per layout,
  check the main step, the agent's real trial of each product on the same four to six jobs (signed up by the owner, every job done
  start to finish with its end, empty, filled, error and settings screens in flow order into shots/<product>/, what blocked it and why)
  into walkthrough.json with its job-by-product matrix, write research.md checking that each claim cites a page the crawl read, write references.json from the best walked screen per job, through the gate's own check and draw
  the owner's page; the agent picks the products, lists the jobs, tries each product on every job, reads the pages, studies each screenshot and chooses the direction. The folder is the
  project's ship.json ui.research (the workdir is the project), and bin/ship ui-references refuses the PR until it commits that file and
  its description cites the references.

trigger_when:
  - "A ticket needs its stage 1 research (sdlc/sdlc.json, Research checked and saved): competitors, similar products, how they work."
  - The owner asks to research a product, a competitor or a market of products.
  - A task builds or redesigns a screen, page, landing page, email or any other UI a person sees.
  - "`bin/ship ui-references` refused a UI change for lack of references."

do_not_use_when:
  - "The ticket's research is already saved with its crawl.json and walkthrough.json, or the ticket says `Research: none needed, <why>`."
  - The session already has a references.json, crawl.json and walkthrough.json for this topic that the gate accepts.

requires:
  interpreter:
    name: python
    version: "3.10"
  tools:
    - node
    - git

steps:
  - name: prepare
    kind: execution
    description: Open the topic's folder under the project's ui.research folder.
    inputs:
      - name: topic
        type: string
        description: The screen in a few words, such as "CareHub landing page".
      - name: screen
        type: string
        description: What the screen is for, who uses it and what they must be able to do.
      - name: minimum
        type: integer
        description: How many studied references the project's ship.json ui.minReferences asks for (3 when unset).
    script: scripts/prepare.py
    timeout: 30
    outputs:
      - name: folder
        type: string
        description: <ui.research>/<topic>/ in the project.
      - name: references_file
        type: string
        description: Where references.json will be written.
    inputs_to: candidates

  - name: candidates
    kind: client_task
    description: Name the real products whose screen does the same job.
    inputs:
      - name: topic
        type: string
      - name: screen
        type: string
      - name: minimum
        type: integer
    template: assets/candidates.md
    outputs:
      - name: candidates
        type: list[*]
        description: Each {name, url}, at least minimum plus one.
    inputs_to: jobs

  - name: jobs
    kind: client_task
    description: List the four to six jobs a user does on the screen, each with what done looks like, to try in every product.
    inputs:
      - name: topic
        type: string
      - name: screen
        type: string
      - name: candidates
        type: list[*]
    template: assets/jobs.md
    outputs:
      - name: jobs
        type: list[*]
        description: Each {id, job, done_when}, at least four.
    inputs_to: capture

  - name: capture
    kind: execution
    description: Screenshot each page with headless Chrome.
    inputs:
      - name: folder
        type: string
      - name: candidates
        type: list[*]
    script: scripts/capture.py
    timeout: 900
    outputs:
      - name: captured
        type: list[*]
        description: Each {name, url, screenshot}, with an error when nothing captured it.
    inputs_to: crawl

  - name: crawl
    kind: execution
    description: Crawl every page of each product's site, list what was read and what was not, and screenshot one page per layout.
    inputs:
      - name: folder
        type: string
      - name: candidates
        type: list[*]
    script: scripts/crawl.py
    timeout: 7200
    outputs:
      - name: crawled
        type: list[*]
        description: Each {name, url, visited, failed, skipped, layouts}, the counts and one {pattern, url, pages, screenshot} per layout.
      - name: crawl_file
        type: string
        description: crawl.json beside references.json, every visited url and every url not read with its reason.
    inputs_to: use

  - name: use
    kind: client_task
    description: The main step. Sign up for a real trial of every product (the owner signs in) and do every job in each start to finish, a screenshot per distinct screen.
    inputs:
      - name: jobs
        type: list[*]
      - name: topic
        type: string
      - name: screen
        type: string
      - name: folder
        type: string
      - name: crawl_file
        type: string
    template: assets/use.md
    outputs:
      - name: walks
        type: list[*]
        description: Each {name, flows [{flow, job, status, reason, account, owner, unseen, steps [{action, url, saw, screenshot, gate, state, blocker}]}]}, status done, blocked, needs-account or declined.
    inputs_to: walkthrough

  - name: walkthrough
    kind: execution
    description: Check every product did every job to its end screen with its states, every screen has its screenshot, write the job-by-product matrix, and stop to ask the owner for each account a flow needs.
    inputs:
      - name: jobs
        type: list[*]
      - name: folder
        type: string
      - name: crawl_file
        type: string
      - name: walks
        type: list[*]
    script: scripts/write_walkthrough.py
    timeout: 60
    outputs:
      - name: walkthrough_file
        type: string
        description: walkthrough.json beside crawl.json, the jobs, every flow with each step and its screenshot, and the job-by-product matrix.
      - name: flows
        type: integer
        description: How many flows were walked.
    inputs_to: study

  - name: study
    kind: client_task
    description: Look at each walked screen and write what we take and what we avoid.
    inputs:
      - name: topic
        type: string
      - name: folder
        type: string
      - name: captured
        type: list[*]
      - name: crawled
        type: list[*]
      - name: walkthrough_file
        type: string
      - name: minimum
        type: integer
    template: assets/study.md
    outputs:
      - name: studied
        type: list[*]
        description: Each {name, job, url, screenshot, screenshot_source?, takeaway, avoid}, the best walked screen of the product itself for that job from walkthrough.json.
    inputs_to: findings

  - name: findings
    kind: client_task
    description: Read the crawled pages of each product and write what it does, each point citing the page that says so.
    inputs:
      - name: topic
        type: string
      - name: screen
        type: string
      - name: crawl_file
        type: string
    template: assets/findings.md
    outputs:
      - name: findings
        type: list[*]
        description: Each {name, summary, points [{text, source, kind}]}, kind observed or inferred, a source on the product's site being a page the crawl read.
    inputs_to: research

  - name: research
    kind: execution
    description: Write research.md from the findings, the crawl and the walkthrough, refusing a claim that cites a page the crawl did not read.
    inputs:
      - name: folder
        type: string
      - name: topic
        type: string
      - name: screen
        type: string
      - name: crawl_file
        type: string
      - name: walkthrough_file
        type: string
      - name: findings
        type: list[*]
    script: scripts/write_research.py
    timeout: 60
    outputs:
      - name: research_file
        type: string
        description: research.md beside crawl.json and references.json.
      - name: research_line
        type: string
        description: The ticket's Research line, naming research.md, its visited-url list crawl.json and walkthrough.json.
    inputs_to: write

  - name: write
    kind: execution
    description: Write references.json from the best walked screen per job and check it with the gate's own check.
    inputs:
      - name: folder
        type: string
      - name: topic
        type: string
      - name: walkthrough_file
        type: string
      - name: studied
        type: list[*]
      - name: minimum
        type: integer
    script: scripts/write_references.py
    timeout: 60
    outputs:
      - name: written
        type: string
        description: The references.json the gate accepts.
      - name: complete
        type: integer
        description: How many references it holds.
    inputs_to: direction

  - name: direction
    kind: client_task
    description: Choose the direction, naming the reference behind each choice.
    inputs:
      - name: topic
        type: string
      - name: references_file
        type: string
    template: assets/direction.md
    outputs:
      - name: direction
        type: string
        description: Three to five sentences.
    inputs_to: page

  - name: page
    kind: execution
    description: Draw the owner's references page beside references.json, read-only (the verdicts are given on Pane Approvals cards).
    inputs:
      - name: folder
        type: string
      - name: topic
        type: string
      - name: references_file
        type: string
      - name: direction
        type: string
    script: scripts/page.py
    timeout: 60
    outputs:
      - name: page
        type: string
        description: references.html.
      - name: files
        type: object
        description: The screenshots to publish with the page, each published path to its file.
    inputs_to: owner

  - name: owner
    kind: client_task
    description: Open the page beside the run in Pane, ask the owner for each verdict on Approvals cards, put the verdicts on the ticket and carry the references into the PR.
    inputs:
      - name: page
        type: string
      - name: files
        type: object
      - name: references_file
        type: string
      - name: research_line
        type: string
    template: assets/owner.md
    outputs:
      - name: shown
        type: boolean
        description: True once the page is open in Pane and the verdicts are on the ticket.
    inputs_to: card

  - name: card
    kind: execution
    description: >
      End the research with its decision card (pane/review_card.py), "Are these changes good?" with 3 answers, the recommended
      one worded "Do what is recommended - build the screen from the references marked good"; through the orchestrator in a Pane
      Session, else notify.
    inputs:
      - name: page
        type: string
      - name: shown
        type: boolean
    script: scripts/card.py
    timeout: 86400
    outputs:
      - name: decided
        type: string
        description: build, again or stop, the owner's answer on the card.
    inputs_to: end

  - name: end
    kind: end
    description: The research is saved and the screen may be built; research.md, crawl.json, walkthrough.json and references.json are the record.
    inputs:
      - name: research_file
        type: string
      - name: written
        type: string
      - name: page
        type: string
      - name: shown
        type: boolean
      - name: decided
        type: string

anti_patterns:
  - Researching a product from its home page alone, or from memory; the crawl reads every page and the write-up cites them.
  - Dropping a page the crawl could not read without saying so; crawl.json lists it with its reason, and a page that matters is read another way and cited.
  - Researching a product from its pages, or from a fetch, without trying it; the use step signs up and walks every screen past the login.
  - A trial that stops at onboarding; every product does every job to its end screen, with its empty, filled, error and settings screens.
  - Trying each product on different things; the same jobs in every product make them comparable.
  - A reference that is a marketing page or a login screen; write_references.py takes only the walked screens of a job, past the sign-in.
  - A reference that is a docs, help or support page; it is read as a source, and the reference is the product's own screen (write_references.py labels each `kind`, product or docs).
  - Skipping a flow that needs an account, or typing a password; sign-ins are the owner's, asked for all products in one message.
  - Connecting a real shop or channel, paying, or publishing an agent during a trial.
  - Writing the screen's files before the write step has passed; bin/ship ui-references refuses the change anyway.
  - Using a template gallery, a Dribbble shot or our own earlier page as a reference.
  - A takeaway that cannot be checked, such as "clean and modern".
  - Writing references.json by hand instead of through the write step.
  - Ending the research without its decision card; the card step asks it, and end needs its answer.
  - Asking for the owner's verdicts anywhere but Pane Approvals cards (never a claude.ai artifact or browser storage), or building from a reference the owner marked bad or neutral.
```
