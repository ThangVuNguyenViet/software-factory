# Issue tracker: GitHub Issues

Tickets are GitHub issues, read and written with the `gh` CLI, which infers the repository from `git remote`. Filing a ticket or changing its status needs no commit and no PR: only the issue changes. This repository is ThangVuNguyenViet/software-factory.

Ticket files under `docs/wayfinder/*/issues/` are frozen: file no new ones and edit none, status included. They stay readable and their numbers stay valid for history. To carry on, park or close one, file an issue titled `<title> (ticket <n>)`. From then on that issue's state is the ticket's status and the file's `Status:` line is ignored. GitHub numbers issues and PRs together, so an issue's number can match an unrelated file's number; say which you mean when it matters (`#376` is an issue, `376-*.md` is a file).

## Tickets

- **Create**: `gh issue create --title "..." --body-file <file> --label ready-for-agent --label wayfinder:task`. Say why, what changes and how it is accepted.
- **Read**: `gh issue view <n> --comments`.
- **List**: `gh issue list --state open --json number,title,labels,assignees`, with `--label` and `--state` filters.
- **Status**: open or closed, and one triage label from [triage-labels.md](triage-labels.md): `gh issue edit <n> --add-label "..." --remove-label "..."`. A ticket in progress has an assignee, and a ticket being reviewed has an open PR that says `Closes #<n>`.
- **Type**: a `wayfinder:<type>` label, one of `research`, `prototype`, `grilling`, `task`.
- **Comment**: `gh issue comment <n> --body-file <file>`.

"Publish to the issue tracker" means create an issue. "Fetch the relevant ticket" means read that issue and its comments.

**PRs as a request surface: no.**

## Wayfinding operations

Used by `/wayfinder`. The **map** is one issue, with its tickets as sub-issues.

- **Map**: an issue labelled `wayfinder:map`. Its body holds the Notes, Decisions-so-far and Fog, edited through the API (`gh issue edit <map> --body-file <file>`), never in a committed `map.md`. Supporting contracts, specs and research stay under `docs/wayfinder/<effort>/assets/`. An effort that has a `map.md` keeps it for history: the first new ticket opens a map issue whose body links to that file.
- **Child ticket**: a sub-issue of the map: `gh api --method POST 'repos/{owner}/{repo}/issues/<map>/sub_issues' -F sub_issue_id=<database id>`, where the database id comes from `gh api 'repos/{owner}/{repo}/issues/<n>' --jq .id`, not the number.
- **Blocking**: GitHub's native dependencies, which show in its UI: `gh api --method POST 'repos/{owner}/{repo}/issues/<n>/dependencies/blocked_by' -F issue_id=<blocker's database id>`. A ticket is unblocked when every blocker is closed.
- **Frontier**: open, unassigned, `ready-for-agent` issues with no open blocker and no `parked` label. First by map order, or by number, wins.
- **Claim**: `gh issue edit <n> --add-assignee @me`, before any work.
- **Resolve**: comment the answer under an `## Answer` heading, close the issue (`gh issue close <n> --reason completed`), then add a pointer (gist and link) to the map issue's Decisions-so-far. A resolved ticket closes only its own question: each owner question or follow-up it leaves is answered in place or gets its own ticket, linked from the item. A resolved research ticket closes only its stated question, not vendor uncertainty or implementation acceptance.
- **Park**: add the `parked` label, or close it as not planned.
- **Won't fix**: `gh issue close <n> --reason "not planned"`.

Put tickets labelled `needs-info` to the owner in conversation; they wait on the owner.
