# Where this procedure comes from

The owner's rule "reference before building UI" (orchestrator-rules 1 and 2, hackathon `docs/agents/owner-rules.md`) was prose only:
hackathon-138 built a landing page before any research (hackathon-108 asked why; hackathon#672 asked for a check). This procedure is
the research step a worker runs first; `pi/ao-role-tools/worker-gate.mjs` refuses UI files until it has run, and `bin/ui-references`
refuses the PR until its description cites the references.

The capture is hackathon-138's own fallback (`/tmp/lp138/shoot.sh`: headless Chrome at 1440 wide) behind `ao browser screenshot`, so the
owner sees the same page the session's browser shows. It lives under `procedures/` beside the ship procedure, and `skills/ui-research`
links to it so `bin/agent-skills` makes it visible to Pi. Run it with
`bin/skill-run procedures/ui-research --input start.json`, where `start.json` holds `topic`, `screen` and `minimum`.
`aip validate procedures/ui-research` checks the format; `tests/test_ui_research.py` runs its script steps.
