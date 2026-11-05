Status: claimed
Type: task
Labels:
Parent: ../map.md
Blocked by:
Assignee:

# The Owner Answers With A Button On The Page

## Why

Owner, 2026-11-05, on "reply in the thread with `ship`": asked for a more Claude Code native way, inside the deterministic workflow that spends no model tokens on collecting or applying the verdict.

## What changes

- The review page has a Ship button in the Claude app. It calls a local MCP server, `scripts/ship/verdict-server.py`, which runs the `ship` steps with no model turn.
- A Changes button opens the page's comment composer, so a note can sit on the image or graph it is about.
- A reply in the thread keeps working, for a phone or a browser, where the page cannot reach the Mac.

## Acceptance

- [x] The server records and merges only for the commit the page shows, tested by `scripts/ship/verdict-server.test.mjs`.
- [x] The buttons stay hidden where the page cannot use them, and the reply text stays.
- [ ] The owner merges a real PR with the Ship button. This PR is the first.
