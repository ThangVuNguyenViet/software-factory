# sf-matt ship review and human steps: where Claude still leans (main 0765567)

Already Pane-native: every human step is a profile `ask` card in Approvals (grill rounds, planner's question, unblock, batch decision, Merge); review pages open beside the run with `panels open`; merges only after a card answer. No merge button, no `AskUserQuestion`.

| # | Where | Lean | Pane-native fix | Verdict | Fold into |
|---|---|---|---|---|---|
| 1 | matt-batch:107-119 `launch_run` | drops the run's `harness`, so ticket runs fall back to Claude | forward `--agent-harness`, as sf-step does | Fight | #345 |
| 2 | sf-matt-* and sf-ticket profiles: `runs: claude/...` | Claude is the default | keep; launch with `--harness` | Embrace | #345 |
| 3 | sf-step:234 `ask` | `runpane ask --agent claude` only | the agent from the run (claude or codex); a Pi run uses an agent step | Embrace | #345 |
| 4 | ship-merge:107-111 resolver | headless `claude -p`, not visible | a resolver tab in the PR's Pane, on the run's harness | Fight | #345 |
| 5 | batch-review decide/reread + matt-batch parse_reply | one typed reply parsed by regex | per-PR `notify --ui options --questions` cards, linked to the page | Embrace | #345; Pane gap |
| 6 | sf-matt-pocock answer-round | the card can't show the round | griller posts the round as `notify --questions` cards | Embrace | Pane gap |
| 7 | Matt's skills (code-review, grilling, wayfinder) | Claude sub-agents | check on Pi before switching harness | Gap | #345 |
| 8 | ui-research page.py:76 + reference-verdicts | verdicts kept in a claude.ai artifact db | `panels open` the page + per-reference options cards | Fight | #346 |
| 9 | publishers/claude-artifact, ao, pi; page.py `ship publish` | claude.ai Artifact tool, AO artifacts | `panels open` + `todos attach`; delete the publishers | Replace | #351 |
| 10 | stamp.mjs + request-approval + merge-button | localhost Merge link outside Approvals | the profile's Merge card | Fight | #347 |
| 11 | ship_review.py, report-review, explainer publish.md | `ao artifact` / `ao report`, verdict typed in chat | profile review step; `notify --ui options` Ship/Changes | Replace | #348 |
| 12 | durable-agents.json, durable-run | `claude -p` default | profile agent steps | Replace | #341 |
| 13 | hooks/claude/git-guardrail | a Claude-only hook | keep; ask Pane for a command policy that works with any harness | Gap | Pane gap |

Filed after D-3: #345 (rows 1-5, 7) and #346 (row 8). Rule: review pages live in Pane, never claude.ai artifacts; old ones stay viewable.
Pane gaps: an `ask` step can't show the previous step's summary or links, or ask one question per item. `runpane ask` refuses Pi. No harness-neutral sub-agent or command policy.
