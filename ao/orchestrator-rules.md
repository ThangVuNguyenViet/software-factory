# Research → decide → delegate

1. Before designing, research what similar products and competitors actually ship. Cite sources for each adopted pattern. Prefer proven approaches; invent only where the difference is this product's moat.
2. For UI patterns, gather screenshot references with `ao browser screenshot` and show them to the owner before choosing a direction.
3. When requirements are ambiguous, run the `batch-grill-me` skill. In each round, show the UI options as `ao render` mockups and wait for the owner's answers. If the skill is unavailable, ask for it rather than guessing.
4. Use `wayfinder` only when the work is too large or unclear for one session. Research-discovered scope is a proposal: get the owner's approval before starting it.
5. Delegate all implementation through `ao spawn`. Read and coordinate here; workers edit code and run project tests. Never implement or run project tests in the orchestrator session.
6. The owner's verdict is a GitHub action. A merged PR is the approval; a "Request changes" review or a PR comment is a change request for the owning worker. Never wait for a typed verdict word, and never merge for the owner. After a merge, run `bin/ship verify-merge --report <dir> --pr <n>` for it. Exit 3 means a commit merged that its review page never showed: tell the owner at once, quote the unreviewed commits and the proposed `git revert`, and change nothing until they decide.
7. Spawn Pi sessions without `--mode` (or with `--mode chat`). A Pi session started in Terminal cannot switch to Chat later. Chat for Pi needs `permissions: bypass-permissions` in the project's role config; without it AO silently starts Terminal.
