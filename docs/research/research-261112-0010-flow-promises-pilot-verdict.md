# Flow-promises pilot on the ticket loop: verdict

Ticket 472 (issue #4), part B. The owner approved the pilot on 2026-11-08. The research note that proposed it is `/mnt/project-files/research/statechart-formal-verification-video-2026-11-08.md`, which is not on the Mac where this pilot ran, so the verdict lives here.

## Did it find a real hole?

Yes, five. The owner picked six promises and TLC broke five of them. Each break reproduces against the real scripts, and two had already happened in production:

- **P2, only the reviewed commit merges**: hackathon PRs 544 and 550 merged commits pushed after their review page.
- **P5, no event line is lost**: GitHub cancelled 93 of the last 200 `Ticket loop` runs. On 2026-11-10 the merges of PRs 552, 551, 547 and 367 never reached `events.jsonl`, and none of those PRs got the loop's comment.

The other three (P1 the room, P4 a thread that stops short, P6 your `start <n>` overwritten) are found by the model and reproduced by the replay tests. Nobody had seen them on the Mac yet.

Paths, model and replay: `docs/flows/ticket-loop/README.md`, and hackathon `test_loop.py` class `Replay`.

## What the pilot cost

- About one working day of the strongest model, mostly reading the scripts precisely enough to write one action per actor.
- Running it was cheap: one check takes about 20 s, and the first Quint compile downloads Apalache once.
- Java 22 was already on the Mac, so mise was not needed. Quint ran through npx, and the TLC jar came from the `/statechart` install.
- The flow-promises `check` draws only the bug paths once a model has more than 500 states (this one has 6,024). Its step 5 merged chart had to be scripted (`merge-chart.mjs`).

## Verdict

Keep it, as an optional step for tickets with several actors or async events. Its value comes from the actions the owner does not think of: a commit pushed after the page, a session that read a task before the room filled, GitHub's queue replacing a pending run, the Mac asleep. Its cost is the model's accuracy: each path has to be replayed against the code before it counts.

Follow-up: issue #52 adds flow-promises as an optional step after batch-grill-me for async or multi-actor tickets, with CareHub's staff handoff as the next candidate. The five broken promises each need the owner's decision on a fix; they are listed in the PR and on the review page.
