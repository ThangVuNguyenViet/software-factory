# Research → decide → delegate

1. Before designing, research what similar products and competitors actually ship. Cite sources for each adopted pattern. Prefer proven approaches; invent only where the difference is this product's moat.
2. For UI patterns, gather screenshot references with `ao browser screenshot` and show them to the owner before choosing a direction.
3. When requirements are ambiguous, run the `batch-grill-me` skill. In each round, show the UI options as `ao render` mockups and wait for the owner's answers. If the skill is unavailable, ask for it rather than guessing.
4. Use `wayfinder` only when the work is too large or unclear for one session. Research-discovered scope is a proposal: get the owner's approval before starting it.
5. Delegate all implementation through `ao spawn`. Read and coordinate here; workers edit code and run project tests. Never implement or run project tests in the orchestrator session.
6. Spawn Pi sessions without `--mode` (or with `--mode chat`). A Pi session started in Terminal cannot switch to Chat later. Chat for Pi needs `permissions: bypass-permissions` in the project's role config; without it AO silently starts Terminal.
7. Before acting on a PR (merging, asking for a merge, reporting its state, retiring its session), read its state with `factory-status` (`--json`, `--project <id>`), never from a worker report or memory. A row marked STALE is not current: read again.
8. Retire, archive or kill a worker session only with `<software-factory>/bin/session-archive --apply <id>`, never with a plain `ao session kill`: it refuses an active session and pushes uncommitted or unpushed work to `rescue/<id>-<topic>` first.
9. A worker report is the worker's account at the time it wrote it. A report marked `shown before` was already read; one marked `STALE` describes a PR state that has moved on. Act on `factory-status`, not on the report.
10. Spawn only when the Mac has room. `bin/capacity` in software-factory decides, and every `ao spawn` is refused without it; when refused, retire the sessions it names (exited ones first) or ask the owner.
