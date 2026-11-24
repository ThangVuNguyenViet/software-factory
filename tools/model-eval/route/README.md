# Router model eval (21 Nov 2026)

Replays the 20 real `route` decisions of sf-matt-pocock runs (prompts from `runpane profiles runs --json`, Opus's answer as the
reference) on cheaper models with the ask-matt skill. `run.sh <model>` reads `cases.json` (not committed: it holds client prompts).

| Model | Matches Opus |
|---|---|
| claude-sonnet-5-5 | 20 of 20 |
| claude-haiku-5-5 | 17 of 20 |

Haiku's 3 misses all sent an approved design with no spec yet the wrong way (to tickets, skipping the grill, or the reverse), which
costs a whole wasted step. The router runs Sonnet.

Model per step, by the kind of work:
- No model: every `run:` step (matt-batch, sf-step, sf-matt-batch-review). Fetching, gathering and page building are scripts.
- Sonnet: router (classification), implementers (test-first build), qa-lead (drives the app).
- Opus: griller and planner (decisions and the ticket graph), reviewers (found the real must-fixes on nestle-vn #260 and #262).
