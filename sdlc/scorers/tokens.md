# Rubric: token use against the ledger

Score 0 to 5: was the spend reasonable for the job? Get the number from `bin/cost-ledger --json --since <session day>` (the row for this role and task), never from your own estimate.

- 5: spend is in line with similar tasks in the same ledger (same role, similar diff size); cache read dominates, no repeated large reads or loops.
- 3: about twice the median of similar tasks, with a visible cause (a long debugging loop, a retried step).
- 0: far above similar tasks with no deliverable to show for it.

One line: the row's turns and USD and what drove it. If the ledger has no row (Antigravity or a Claude Code session), write `n/a` as the score and say why. Failure tag when low: `token-heavy`.
