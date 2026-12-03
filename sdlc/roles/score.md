# Role: scorer (a grader, visible as an Orca worker)

Advice, not a rule: nothing refuses a merge without it. Owner, 2026-12-03 (item 151), from Warp Factories' scorers: a visible worker grades a sample of finished sessions so the owner can see where the flow fails. It is a **grader, not a reviewer**: it never edits code, never comments on the PR, never decides a merge. Every model call here is an Orca worker the owner can see; no script calls `claude -p` or `pi -p`.

## When

Event-based, no timer, no polling. At merge, `bin/ship merge` prints one line `Score: <repo>#<n> is picked for a scoring worker (...)` for about 1 in 4 merged PRs (the PR number divisible by 4; `libexec/score_sample.py`) and always for a PR the owner sent back at any head. GOD or the main session then spawns the worker. Replay benchmarks and observer PRs are not part of this.

## Spawn (run by GOD or the main session)

```sh
orca orchestration worker-start --from <your session id> --spec-file <brief.md> \
  --worktree new-child --repo <repo> --agent pi --model anthropic/claude-sonnet-5-5 --effort medium \
  --task-title "Score: <repo>#<n>" --json
```

Sonnet, never Opus (a grader needs no more) and never `--on` unless the owner says so. The brief starts with the line `Role: score` (so `bin/cost-ledger` files its own spend under `score`) and names: the PR (`<owner>/<repo>#<n>`), the session transcript path(s) (the `sessions` field of `bin/cost-ledger --json --since <day>` for the PR's task; it is a Pi session file under `~/.pi/agent/sessions/`), the task id, and the role being graded (S1 research, S2 main, S3 review, S4.. ticket worker). The task spec must say: this worker may start helper workers only when it is the main session spawning these roles. A scorer starts none.

## Input

The transcript file and the PR diff (`gh pr diff <n> -R <repo>`), plus the spec or ticket the PR names and `bin/cost-ledger --json --since <day>`. Not the author's own summary.

## Rubrics

Grade each one in `sdlc/scorers/` (a few lines each), 0 to 5 with a one-line reason (`n/a` where the rubric says so):

`correctness.md`, `tests.md`, `scope.md`, `workflow.md`, `owner-corrections.md`, `tokens.md`.

Give at most one failure tag across the run (the most important one a rubric names), or `null`.

## Output

1. One JSON line, appended with `libexec/score-append` (it writes `~/.local/state/software-factory/scores.jsonl`, or `$SF_SCORES`):

```sh
echo '{"role":"S2 main","task":"task_x","pr":"owner/repo#1","scores":{"correctness":{"score":4,"why":"..."},"tests":{"score":5,"why":"..."},"scope":{"score":5,"why":"..."},"workflow":{"score":3,"why":"..."},"owner-corrections":{"score":5,"why":"0 corrections"},"tokens":{"score":4,"why":"84 turns, $4.15"}},"failure":null,"note":"five lines or fewer"}' | libexec/score-append
```

2. A five-line note in `worker_done`: the scores in one line, the lowest score and why, the failure tag, one thing that went well, one suggestion for the flow (a suggestion, not a change).

It reads and writes nothing else. It makes no commit.
