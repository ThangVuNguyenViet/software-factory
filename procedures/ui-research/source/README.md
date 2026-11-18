# Where this procedure comes from

The owner's rule "reference before building UI" (orchestrator-rules 1 and 2, hackathon `docs/agents/owner-rules.md`) was prose only:
hackathon-138 built a landing page before any research (hackathon-108 asked why; hackathon#672 asked for a check). This procedure is
the research step an agent runs first, under any harness; `bin/ship ui-references` refuses the PR until it commits the references and its
description cites them, and in an AO session `pi/ao-role-tools/worker-gate.mjs` refuses UI files until it has run.

The capture is hackathon-138's own (`/tmp/lp138/shoot.sh`: headless Chrome at 1440 wide), which needs no harness; AO's
`ao browser screenshot` is only a fallback adapter inside an AO session (software-factory#176). It lives under `procedures/` beside the
ship procedure; `skills/ui-research` links to it, `.claude/skills/ui-research` makes it visible to Claude Code and `bin/agent-skills`
to Pi. Run it with
`bin/skill-run procedures/ui-research --workdir <project checkout> --input start.json`, where `start.json` holds `topic`, `screen` and `minimum`.
The owner's verdicts (software-factory#221) need a hosted page with a shared database only the page's owner writes. In Claude Code
that is a claude.ai artifact: publish `references.html` with the Artifact tool, the page step's `files` as its files and its
`capabilities` as its capabilities; read the verdicts with ArtifactData `list` on collection `verdicts` with an `out_dir`, and pass
that folder to `bin/sdlc reference-verdicts --verdicts`. A harness with no such page adapter cannot take verdicts, and the start gate
refuses a UI ticket until one does.
`aip validate procedures/ui-research` checks the format; `tests/test_ui_research.py` runs its script steps.

The crawl and the write-up (software-factory#219) answer the owner's 2026-11-16 complaint that product research was too shallow ("CHECK FOR
ALL PAGES YOU CAN"). `scripts/crawl.py` reads every same-site page of each product into crawl.json and screenshots one page per layout;
`scripts/write_research.py` writes research.md, the `/research` skill's shape (primary sources saved in the repo), refusing a claim whose
page the crawl never read. SDLC stage 1 names this procedure; `tests/test_ui_research_crawl.py` crawls a local fixture site.

The hands-on step (the owner's 2026-11-16 follow-up on software-factory#220: "you need to do ALL, and if you need an account to test
any feature, ask me") has the agent use each product after the crawl: sign up, onboarding, the first core task and each feature in scope,
a screenshot per step. `scripts/write_walkthrough.py` refuses a product nobody used or a step without its screenshot, and stops the run
with the list of accounts to ask the owner for; research.md shows every flow step by step.

The owner's correction the same evening ("find the competitors, and ACTUALLY TRY THEIR PRODUCT") made the trial the main step, modelled
on hackathon's CareHub onboarding research (plans/reports/landing-research/onboarding/, section 5a, 86 screens across 8 products): find
the three to five best products and the local leader, ask the owner once for every sign-up, walk each product past its login, screenshot
every distinct screen into shots/<product>/NN-<what>.jpg, and write what each flow does. write_references.py takes a reference only from a
walked screen past the sign-in. TinyFish fetch returns only the shell of a JavaScript page and stops at a login; TinyFish's web agent can
walk a logged-in flow from a Browser Context Profile the owner signed in to, but it picks its own steps and keeps its step screenshots in
its Runs API (docs.tinyfish.ai, Browser Context Profiles and Runs, read 2026-11-16), so the step prefers a browser the agent drives.

On 2026-11-17 the owner found the trial "a bit shallow": a walk could stop at onboarding and still pass. The jobs step now lists four to
six jobs a user does on the screen, from first value to daily use, and every product is tried on all of them. write_walkthrough.py refuses
a job flow without its end screen or without its empty, filled, error and settings screens (or the reason one cannot be shown), and writes
the job-by-product matrix (steps to the end screen, what blocked it, the friction met) that research.md turns into its "Jobs compared"
table; write_references.py wants a reference for every job some product did, each a screen of that job.
