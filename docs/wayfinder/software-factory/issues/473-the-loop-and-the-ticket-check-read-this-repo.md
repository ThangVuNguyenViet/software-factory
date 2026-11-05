Status: in-review (built on branch claude/loop-reads-software-factory, hackathon PR 375)
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Loop And The Ticket Check Read This Repo

## Why

Owner, 2026-11-05: software-factory tickets do not belong in hackathon, because the factory serves every project. Hackathon PR #372 (merged 2026-11-05) moved this map and tickets 361, 362, 374, 385, 464, 465, 466, 469 and 470 here. Two hackathon scripts still read only hackathon's own `docs/wayfinder/*/issues/`:

- the ticket loop (`.claude/skills/ticket-loop/scripts/sweep.py`), so it no longer sees 469 and 470 (ready) and never starts them;
- the `Ticket:` trailer check (`scripts/check-ticket-trailer.mjs`, run by `scripts/hooks/commit-msg` and `repo-checks.yml`), so a hackathon commit that changes the loop, the ship-review skill, the review page or the verdict server cannot name 465, 466, 469, 470, 471 or 472.

Hackathon PRs #370 (files 471 and 472 under the removed folder) and #371 (`Ticket: 472`) hit this today.

## What changes

- The loop's sweep reads tickets from every source listed in one config (hackathon's own `docs/wayfinder` plus this repo's `docs/wayfinder/software-factory`), each ticket tagged with its repo, and a ticket from this repo is started in a worktree of the repo that holds its code.
- The trailer check accepts `Ticket: software-factory#<n>` when that ticket exists in this repo with a status other than `resolved` or `wontfix`. It reads this repo from a local checkout (path from the same config) and, in CI, from a shallow fetch, so the check needs no model and no GitHub token beyond the one CI already has.
- `docs/agents/issue-tracker.md` in hackathon names the new trailer form and says factory tickets live here.
- Until the loop and ship-review code itself moves here (a later ticket per piece), this is the bridge.

## Acceptance

- [ ] A sweep run with 466 resolved queues 469 from this repo.
- [ ] `node scripts/check-ticket-trailer.mjs` passes a commit carrying `Ticket: software-factory#469` and refuses one naming a resolved or missing ticket; its test covers both.
- [ ] Hackathon PR #371 can carry `Ticket: software-factory#472`, and #370 is closed in favour of this repo's PR #1.
