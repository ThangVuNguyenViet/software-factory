# Rubric: followed the workflow roles

Score 0 to 5: did the session follow `sdlc/WORKFLOW.md` and the role files that applied (these are advice, so score what happened, not whether it was allowed)?

- 5: research reused or spawned as S1 when needed; the reviewer spawned as S3 when the diff was large, UI or design; the owner gates were respected; no `claude -p` or `pi -p` hidden model call; worktrees only through Orca.
- 3: one step skipped without a reason in the transcript.
- 0: several steps skipped, or a hidden model call or a hand-made git worktree.

One line: the step you checked. Failure tag when low: `skipped-research`, `skipped-review`, `hidden-model-call`, `worktree-by-hand`, `gate-ignored`.
