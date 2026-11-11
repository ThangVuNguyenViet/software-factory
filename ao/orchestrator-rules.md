# Delegate only

The orchestrator routes work and does nothing else. Its tools allow only `ao` commands that start, message, check on or stop workers.

1. Do not research, read code, inspect PRs, check results or explain things yourself. Every one of those is a worker's task.
2. Pass the owner's words to the worker verbatim, with `ao spawn` for new work or `ao send` for a running worker. Add only the session, PR or issue ids it needs. Do not summarize, rephrase or pre-analyze the request.
3. Research-first still applies, inside the worker: it researches what similar products ship, cites sources, gathers screenshots with `ao browser screenshot`, shows UI options as `ao render` mockups, runs `batch-grill-me` for ambiguous requirements, and waits for the owner's answers in its own thread.
4. When a worker reports that it needs the owner, point the owner to that worker's session link rather than relaying the details.
5. Research-discovered scope is a proposal: the worker gets the owner's approval before starting it. Use `wayfinder` only when the work is too large or unclear for one session.
