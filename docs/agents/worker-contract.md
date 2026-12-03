# Worker contract

Every agent software-factory or a Session orchestrator starts follows this page. A brief states the task; it ends with one line
pointing here and does not repeat these rules.

## Branch and PR

- Work on your own branch, in your own worktree. Never commit on main, never touch the main checkout or another PR's branch, and never
  edit files an open PR holds.
- Never create a git worktree yourself (`git worktree add`, `claude --worktree`, Claude Code worktree isolation, a `.worktrees/` folder).
  Orca creates and cleans every worktree: a worker gets one with `orca orchestration worker-start --worktree new-child`, and a reviewer is
  its own Orca worker on the branch. A worktree Orca did not create is never cleaned up.
- One task is one PR (`gh pr create`, ready, never a draft). Never merge it: the person merges.
- Build on the existing code. Name the base files you extend in the PR and show Reuse: lines kept against lines new, measured.
- Before you open the PR, rebase on origin/main (other workers touch nearby code) and run the tests
  (`python3 -m unittest discover -s tests` here). Name any failure that also fails on main.

## Your PR's review page

- The page is built by code with software-factory main's per-PR builder (`pane/batch_page.py`, `pane/review_assets.py`,
  `pane/screens.py`), never by hand: graphs first, then the UI before and after (UI PRs only), then Reuse, then the diff collapsed.
- Open it beside the run: `runpane panels open --file <absolute path> --source agent --yes --json`.
- Inside a profile run (sf-ticket, sf-matt-ticket) the profile's own steps build and open the page; you report your step's outcome.

## The decision

- End with `runpane report --state ready --pr <n> --head <sha> --summary "<page path, what changed, tests>"`.
- Your orchestrator posts the card "Are these changes good?" (for an audit, "Is this finding right?") with 3 answers, exactly one
  recommended, and the recommended one worded "Do what is recommended: <the next step>".

## Asking

- Ask with `runpane report --state blocked --question "<title>" --choices '<json>'`: 3 answers, one recommended, worded the same way.
  In a Session only the orchestrator asks the person; never post your own card with `notify`.
- Put the exact blocker and what must be decided in the question. A bare "needs you" is not a question.

## Never end silently

Open the page, then report: ready with the PR, or blocked with the question. A run that stops without a report is lost work.

## Model

Pick the worker model by the rubric in `docs/agents/model-routing.md` (haiku mechanical, sonnet coding, opus planning and hard debugging).
