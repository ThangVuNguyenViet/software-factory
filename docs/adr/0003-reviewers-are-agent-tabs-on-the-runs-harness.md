# Reviewers and resolvers are agent tabs on the run's harness, never headless calls

Status: accepted (owner, grill round 2, 2026-11-21)

The graphs, the UI review and the merge-conflict resolver each run as an agent in a tab of the run's Pane, on the run's harness, where the owner can watch them. Nothing in sf-step or ship-merge calls `runpane ask` or `claude -p`.

`runpane ask` is headless, has no tab and refuses Pi, and `claude -p` ties the step to one vendor. Branching by harness (`runpane ask` for claude and codex, agent steps for Pi) would keep two paths to test. One path in tabs works on every harness and keeps the work visible. Pane profiles have no read-only agent option (validateProfile allows only runs, effort, reads and skills on an agent), which is a Pane gap.
