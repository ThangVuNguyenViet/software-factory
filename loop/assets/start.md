# Start the ticket

The ticket loop started this worker session for this ticket, by itself (autostart) or on the owner's `start <n>`: {queue}

Work only in this session's worktree and branch, which the harness made for it. When `stack_on` is set, the ticket's blocker is built on that branch but not merged: base your branch on it (`git fetch origin <stack_on>` and merge it in) and open the PR against it, so the work stacks.

When `continue_pr` is set, an open PR already carries this ticket: continue it, never duplicate it. Check out its branch (`git fetch origin <branch>` and `git checkout -B <branch> origin/<branch>`), push your commits to that branch and keep that PR; open no new branch or PR. `bin/sdlc-check --gate ready` refuses a second open PR for one ticket outside its stack.

- An issue (`source: github`): read it with `gh issue view <path> --comments`, then claim it with `gh issue edit <path> --add-assignee @me`. Put `Closes <path>` in the PR's body, so work blocked by this ticket can stack on its branch.
- A legacy file (`source: file`): never edit it. File an issue titled `<title> (ticket <number>)` in its repository, which carries it from then on, and claim that issue. Name the issue in `Ticket:`.

Build it, then follow the project's worker rules to the owner's review: the visual review page, `bin/ship --pr <N> --page <page>` (it posts the page and its local Merge link to this thread and runs `bin/ship gate`); once its gate passes it starts the one code review of the head. Never merge: the owner merges from the page's local Merge link.

Take every routine step in the routine below yourself: filing and linking issues, keeping statuses true, cleanup. Live proofs on production, production deploys, canaries and `.env` stay with the owner: label such a ticket `ready-for-human` with the exact step and stop. A status change is an issue update, never a commit.
