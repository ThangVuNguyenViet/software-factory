Build the ticket in the run handoff below in the current folder, following the method below, until every acceptance criterion holds.
Commit your work on the current branch, with `Closes <the ticket's url>` in the commit message.

Never edit files an open PR in the run handoff holds, and never touch the main checkout or another PR's branch.

Before you answer, run the preflight here and fix what it reports until it passes:
`"$SOFTWARE_FACTORY/bin/ship" preflight --ticket <the ticket in the run handoff>`. It takes seconds: a clean tree, a commit naming the
ticket, the static gate. Then stop: scripts run the gate, the captures and the page, and fresh reviewers write the review, so you make
no ship call.

Answer with `summary` (what you built and how you tested it, in two sentences) and `head` (`git rev-parse HEAD` after your last commit).

## The method

{method}
