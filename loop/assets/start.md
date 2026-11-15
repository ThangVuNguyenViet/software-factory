# Start the ticket

The ticket loop started this worker session for this ticket, by itself (autostart) or on the owner's `start <n>`: {queue}

Work in your own git worktree and branch, never in the main checkout. When `stack_on` is set, the ticket's blocker is built on that branch but not merged: base your branch on it (`git fetch origin <stack_on>` and merge it in) and open the PR against it, so the work stacks.

- An issue (`source: github`): read it with `gh issue view <path> --comments`, then claim it with `gh issue edit <path> --add-assignee @me`. Put `Closes <path>` in the PR's body, so work blocked by this ticket can stack on its branch.
- A legacy file (`source: file`): never edit it. File an issue titled `<title> (ticket <number>)` in its repository, which carries it from then on, and claim that issue. Name the issue in `Ticket:`.

Build it, then follow the project's AGENTS.md and software-factory's SDLC (`sdlc/WORKFLOW.md`) to the owner's review: the local gate, the visual review page for the head, and the terminal ship command on it. Never merge: the owner merges by running that command.

Take every routine step in the routine below yourself: filing and linking issues, keeping statuses true, cleanup. Live proofs on production, production deploys, canaries and `.env` stay with the owner: label such a ticket `ready-for-human` with the exact step and stop. A status change is an issue update, never a commit.
