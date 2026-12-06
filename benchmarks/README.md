# Replay benchmarks (#661)

`replay.jsonl` is the fixed suite: past decisions the factory made with a model, each with its right answer. One JSON object per line.

| kind | what was decided | right answer | other fields |
| --- | --- | --- | --- |
| `route` | where an idea went: an open design session (its issue number) or `new` | the owner's redirect when he made one, else the decision | `from` (`GOD chat` replays with GOD's SOUL and model, anything else with the intake's classifier), `idea`, `facts` (the open sessions the decision saw), `at` |
| `ui` | the cheap model's guess whether an issue changes screens | whether the merged PR changed UI files | `title`, `body`, `pr`, `pin` (the PR head the files were read at) |

- `bin/dispatch bench freeze` adds what the record holds and the suite lacks (GOD's `routes.jsonl`, the done tasks' `ui-guess` and `ui-files`). It never rewrites a case, so a score moves only when a prompt, a system prompt or a model moves.
- `bin/dispatch bench run --at <ref>` asks every case with the code of that commit: `dispatcher/` and `god/` come from `git archive` of the sha, and a child python builds each prompt there.
- `bin/dispatch bench compare [--base origin/main] [--head HEAD] [--task <owner/repo#n>]` runs both commits and lists the cases the change broke (`regressions`) and fixed. With `--task` its line goes on the task for that head.

Answers are kept in `<state>/bench/answers.jsonl` by model, system prompt and prompt. A case whose prompt is the same at both commits is asked once, and running the same commit again asks nothing.

Run `compare` before a change to `dispatcher.yaml`, a brief (`dispatcher/workers.py`, `classify.py`, `route.py`, `fold.py`, `sdlc/roles/`) or GOD's `SOUL.md`, `SYSTEM.md` or `settings.json` merges. `worker-done` prints a note when such a PR has no result for its head. The note is advisory and does not block.

Not covered yet: worker briefs replayed as whole worker runs (a past task rebuilt at its base commit and judged against the merged PR), and fold guesses, which have no recorded right answer.
