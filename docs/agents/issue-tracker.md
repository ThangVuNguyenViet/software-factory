# Issue tracker: GitHub Issues

Tickets are GitHub issues, read and written with the `gh` CLI, which infers the repository from `git remote`. Filing a ticket needs no commit and no PR. This repository is ThangVuNguyenViet/software-factory.

Ticket files under `docs/wayfinder/*/issues/` are frozen: file no new ones. They stay readable and their numbers stay valid for history. An open one can still be worked and closed in place, with its `Status:` line. GitHub numbers issues and PRs together, so a new issue's number can match an old file's number; say which you mean when it matters (`#376` is an issue, `376-*.md` is a file).

## Tickets

- **Create**: `gh issue create --title "..." --body-file <file> --label ready-for-agent --label wayfinder:task`. Say why, what changes and how it is accepted.
- **Read**: `gh issue view <n> --comments`.
- **List**: `gh issue list --state open --json number,title,labels,assignees`, with `--label` and `--state` filters.
- **Status**: one triage label from [triage-labels.md](triage-labels.md): `gh issue edit <n> --add-label "..." --remove-label "..."`. A ticket in progress has an assignee, and a ticket being reviewed has an open PR that says `Closes #<n>`.
- **Type**: a `wayfinder:<type>` label, one of `research`, `prototype`, `grilling`, `task`.
- **Comment**: `gh issue comment <n> --body-file <file>`.

"Publish to the issue tracker" means create an issue. "Fetch the relevant ticket" means read that issue and its comments.

**PRs as a request surface: no.**

## Wayfinding operations

Used by `/wayfinder`. The **map** is one issue, with its tickets as sub-issues.

- **Map**: an issue labelled `wayfinder:map` holding the Notes, Decisions-so-far and Fog. Supporting contracts, specs and research stay under `docs/wayfinder/<effort>/assets/`. An effort that has a `map.md` keeps it for history: the first new ticket opens a map issue whose body links to that file, and decisions go on the issue from then on.
- **Child ticket**: a sub-issue of the map: `gh api --method POST 'repos/{owner}/{repo}/issues/<map>/sub_issues' -F sub_issue_id=<database id>`, where the database id comes from `gh api 'repos/{owner}/{repo}/issues/<n>' --jq .id`, not the number.
- **Blocking**: GitHub's native dependencies, which show in its UI: `gh api --method POST 'repos/{owner}/{repo}/issues/<n>/dependencies/blocked_by' -F issue_id=<blocker's database id>`. A ticket is unblocked when every blocker is closed.
- **Frontier**: open, unassigned, `ready-for-agent` issues with no open blocker. First by map order, or by number, wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, before any work.
- **Resolve**: comment the answer under an `## Answer` heading, close the issue, then add a pointer (gist and link) to the map's Decisions-so-far. Close as not planned (`gh issue close <n> --reason "not planned"`) for `wontfix`. A resolved ticket closes only its own question: each owner question or follow-up it leaves is answered in place or gets its own ticket, linked from the item. A resolved research ticket closes only its stated question, not vendor uncertainty or implementation acceptance.

Put tickets labelled `needs-info` to the owner in conversation; they wait on the owner.
