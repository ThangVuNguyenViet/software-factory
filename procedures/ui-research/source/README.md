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
