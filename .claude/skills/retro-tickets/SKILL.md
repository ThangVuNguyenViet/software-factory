---
name: retro-tickets
description: "Run a retrospective whose findings become work: start from the earlier retros' recommendations and their tickets, read Pane's cost and run numbers and the ship procedure (not one session's transcript), and end with every recommendation filed as a ticket or marked won't do, checked by `bin/sdlc retro-check`. Use for any retro, cost review or 'why was this slow or expensive' question in a repository that ships through software-factory, or for /retro-tickets."
---

# Retro that ends in tickets

Earlier retros found real waste and nothing changed. Their recommendations were never filed. Each retro read one session, so it counted restarts without asking what caused them. A retro is done only when `bin/sdlc retro-check <report>` passes.

`$SF` below is software-factory: `$SOFTWARE_FACTORY`, else `~/Workspace/software-factory`.

## 1. Start from the earlier retros

1. List every `retro-*.md` in the repository's `plans/reports/`. The report you write goes in the same folder.
2. For each earlier report, take every recommendation and find its ticket. Check the ticket's state with `gh issue view <url> --json state`.
3. A recommendation with no ticket is a finding of this retro. Carry it into your Recommendations, unless the owner turned it down.
4. Write the `## Earlier recommendations` section first. Name each earlier report by its file name. Give each recommendation its ticket link and state, or "never filed".

## 2. Read the machine, not one session

For any retro about cost, time, waiting or tokens, read these before any transcript.

- **Cost, across every session.** Run `"$PANE_RUNPANE_BIN" panes cost --json` (tokens and estimated cost per Pane, last 30 days; `--repo` narrows it) and `"$PANE_RUNPANE_BIN" profiles runs --json` (each run's profile, state and step). `$SF/bin/ship runs` lists the detached ship runs.
- **The procedure that started each run.** These are the places that call `bin/ship gate`. For each gate run you counted, find the line that fired it and ask why it fires, not only how to make it cheaper.
  - `$SF/procedures/ticket/SKILL.md` and its `scripts/`
  - `$SF/bin/ship`: `gate()`, the tree cache and the change-id carry
  - `$SF/libexec/pr-rebase`, `$SF/libexec/ship-merge`, `$SF/libexec/merge-button`
  - the project's own `scripts/ship/`, if it has one
- **Then the transcripts, across sessions.** Look in `~/.claude/projects/*/*.jsonl` or the session search tool. Count each restart with its cause. Never count restarts in only one session.

## 3. Write the report

Write the report to `plans/reports/retro-<yymmdd>-<hhmm>-<slug>.md`, with these sections in this order:

1. **Bottom line:** two or three sentences.
2. **`## Earlier recommendations`:** from step 1.
3. **Findings:** root causes, most severe first. Back each one with a number and its source.
4. **`## Recommendations`:** one top-level item per recommendation.

## 4. File every recommendation

1. Write a `tickets.yaml` for the recommendations that are new work. Use the effort's map, a `Research:` line and acceptance criteria.
2. File them with `$SF/bin/sdlc file-tickets tickets.yaml`. It is idempotent on the title, so a rerun files nothing twice.
3. Put each ticket's full link (`https://github.com/<owner>/<repo>/issues/<n>`) in its recommendation. A bare `#n` does not count.
4. A recommendation nobody will build says `won't do: <why>`. For example, the owner turned it down, or another ticket already covers it (link that ticket instead).
5. Run `$SF/bin/sdlc retro-check plans/reports/<report>.md`. It fails naming each item with no ticket and no reason and each earlier retro not named. Fix the report until it passes, then hand the report to the owner with the ticket links.
