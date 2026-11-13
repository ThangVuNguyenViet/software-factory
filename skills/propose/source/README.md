# Where this procedure comes from

Compiled from the hackathon ticket loop's prose step `.claude/skills/ticket-loop/assets/propose.md` (copied beside this file as `propose-prose.md`, at hackathon `00eb4da13`), and from software-factory#16, whose plan the owner approved on 2026-11-07 (https://claude.ai/artifact/EftRU47WSgx9w1FsdfWBvD; notes in `/mnt/project-files/research/skills-determinism-audit-2026-11-06.md`).

The prose's six steps became this graph, with the lookups and API calls moved into scripts in `bin/`:

| Prose step | Here |
| --- | --- |
| 1. Check saved research first | `prior`: `bin/find-prior-research` ranks memory, `/mnt/project-files/research`, `docs/research`, `docs/wayfinder/*/assets`, the grill logs and closed issues |
| 2. Place it with Wayfinder | `prepare`: `bin/wayfinder-frontier`, one GraphQL call; `relevant`: a decision; `pick`: the agent |
| 3. `/batch-grill-me` | `grill`: the agent asks only what the record does not answer; `log-grill`: `bin/grill-log` saves the round, so it is never asked again |
| 3b. Flow promises (software-factory#52) | `flows`: for an idea with several actors or async events, the optional flow-promises check; its seed goes in `docs/flows/<flow>/` |
| 4. Research only what is missing | `research`: the agent |
| 5. The idea explainer (software-factory#11) | `explain`: the domain-explainer procedure (software-factory#15); `verdict`: the owner's `ship` or `changes` |
| 6. File the tickets yourself | `write-tickets`: the agent writes `tickets.yaml`; `file`: `bin/file-tickets`, idempotent on the title |

AIP has no step kind for a person, so the two places the owner answers (`grill`, `verdict`) are `client_task` steps that end the agent's turn and wait. AIP also allows one `end` step and one producer per key, so every branch meets at `report`, which reads the run's folder and says what was filed.

`references/issue-tracker.md` is a copy of `docs/agents/issue-tracker.md`; `tests/test_propose_skill.py` fails when they differ.

Run it with `bin/skill-run skills/propose --workdir <project checkout> --input start.json`, where `start.json` holds `signal` and `map`. `aip validate skills/propose` checks the format.
