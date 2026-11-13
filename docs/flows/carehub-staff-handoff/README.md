# CareHub's staff handoff, checked

A model of one CareHub conversation passing between the bot and the shop's staff: the customer writes, the bot answers, asks staff a question or hands the chat over, and staff take over, reply in the inbox or in Seller Center, end the chat, answer the question or hand the chat back, while the question's DBOS workflow and the owner's 30-minute pause run on their own clock. All of them act in any order. TLC checks the model against five promises (issue #52, the first flow after the ticket loop to get the optional flow-promises step). It follows bkase's `flow-promises` skill, as `docs/flows/ticket-loop/README.md` does.

Written against hackathon at `493dcb136`: `services/carehub-inbox/src/channel.ts` (`pollConversation`, `replyToQuestion`, `answerCustomer`, `staffKeeps`), `app.ts` (the takeover, resume, reply and question-answer routes), `store.ts` (`setOwnership`, `handOff`, `askStaff`, `answerQuestion`, `expireQuestion`, `unclaimedAnswers`, the inbox list), `staff-session.ts` (`staffHold`, `currentStaffState`), `staff-questions.ts` (the question's workflow, `cancelOpen`), `staff-reply-due.ts` and `web-chat.ts`.

![One CareHub conversation, every model state merged into what staff see](staff_handoff-full.svg)

## The promises

Nobody was watching when this ran, so the agent picked these five on 2026-11-13 from what CareHub's README already promises staff and the owner. The owner keeps, changes or drops each one on the review page; a change goes into `gen.mjs` and the check runs again.

| # | The promise | Holds? | Shortest path TLC found | Replayed? |
|---|---|---|---|---|
| P1 | While staff hold a chat (they took it over, wrote in the last 30 minutes, or the bot handed it to them), the bot sends the customer nothing. | **Breaks** | The customer writes → the bot picks up the message → the bot checks nobody took over → staff press Take over → the bot sends its reply. `answerCustomer` reads `takenOver`, then the platform's newest page, then sends; a takeover after the read is never seen. The README's "a takeover while the agent works wins" holds only up to that read. | Yes |
| P2 | A question that a takeover or a handoff cancelled never makes the bot write to the customer. | **Breaks** | The bot asks staff a question → staff answer it → the bot hands the chat to staff (which cancels the question) → staff end the chat in Seller Center → the question's workflow takes the answer → the bot replies from it. The answer was saved while the question was open, so it is a `staff_answer`, not a note; `cancelOpen` closes the question first, but the workflow (or, after a restart, `unclaimedAnswers`) still runs the answer's turn once staff no longer hold the chat. | Yes, through `unclaimedAnswers` after Hand back to bot |
| P3 | A customer message nobody answered never sits under Bot answering while the bot will not answer it. | **Breaks** | Staff reply in Seller Center → the customer writes → the bot picks up the message. The bot claims it (`markHandled`), sees staff's pause (`STAFF_ACTIVE`) and leaves it, and never reads it again; ownership is still `bot`, so the inbox lists it under Bot answering. When the pause ends, nobody has answered it. | Yes |
| P4 | After Hand back to bot, the bot answers the customer's next message. | **Breaks** (TikTok only) | Staff reply in the inbox → the customer writes → staff press Hand back to bot → the bot picks up the message. Staff's reply is on the platform less than 30 minutes ago, and only the web chat records the hand-back as an End chat (`released`); a TikTok chat keeps staff's reply, so the bot leaves the message to staff who just left. | Yes |
| P5 | A chat shows a staff reply as due only while staff hold it. | **Breaks** | The customer writes → the bot picks up the message → the bot hands the chat to staff → staff end the chat in Seller Center. `staffReplyDueAt` clears only on a staff message after the handoff; End chat, Hand back to bot or the pause running out give the chat to the bot but leave it under Needs staff with a reply due in 12 hours. | Yes, with Hand back to bot (same row) |

`NoDeadlock` holds too. TLC visited 42,646 states in about 20 s.

Each path is replayed against the real service in hackathon's `services/carehub-inbox/test/staff-handoff-replay.test.ts`, one step per action, on the test database with DBOS launched (the `staff-question-seam`). Each is an `it.fails`: it passes while the promise breaks, and fails the day a fix lands, so the marker comes off with the fix. Two replays reach the same state by a step TLC also allows: P2 delivers the late answer through `unclaimedAnswers` after Hand back to bot (TLC's path uses End chat and the workflow's own receive), and P5 hands back instead of ending the chat.

## What the model leaves out

- One conversation, at most two customer messages and one question to staff, so TLC ends. Five open questions, several staff members and other chats are left out.
- The quiet period (a burst is one turn), the 30-minute reply window (`TOO_LATE`), the release (testers, percentage, pause) and TikTok's own Chatbot hours: none of them decides a promise here.
- A send that fails (`SEND_FAILED`, flagged `TECHNICAL`), the question's reminder and its workflow failing or being given up on.
- Time is three switches: the pause since staff's last message, the pause since the takeover, and the question's 30 minutes of staff time. A late answer to an expired question is modelled; its 7-day lifetime is not.
- The web chat and the server API share the reply path; the only difference the model keeps is `released` on Hand back to bot. A web chat has no Seller Center, so staff reply only in the inbox there.

## Files

- `gen.mjs`: writes `staff_handoff.qnt`. Each action names only what it changes and the generator keeps the rest, so a frame condition is never forgotten. Edit it, then `node gen.mjs staff_handoff.qnt <hackathon sha>`.
- `staff_handoff.qnt`: the model. One variable per thing staff or the owner can see, one action per thing an actor or the world does.
- `staff_handoff.cfg`: the promises TLC checks. `view.mts`: the words on each state and arrow.
- `staff_handoff.mmd` / `.svg`: the check's own chart. It draws only the bug paths, because the model has more than 500 states.
- `staff_handoff-full.mmd` / `.svg`: every state and step merged into what staff see (flow-promises step 5), drawn by `../ticket-loop/merge-chart.mjs` with the render-only view `view-full.mts`. A state marked as breaking a promise holds only model states that break it: P3's label is a claimed customer message with no turn running under Bot answering, P5's is a reply due while staff do not hold the chat, and P1, P2 and P4 hold every state after their break. Everything else merges: "customer waiting" is folded in, a handoff and a takeover both read "staff hold it", and the bot's turn on an answer shares the arrows of its turn on a customer message. Hidden steps (all of each): the two pauses running out, the question expiring, the workflow taking the answer, and the bot's two checks before sending. The check and its report still run on the full model.

## Check it again

Needs Java 21 or later and Node 22.18 or later. Quint 0.33.0 comes through npx, and the TLC jar is the `/statechart` skill's (`~/.dsh/tools/tla2tools.jar` here). Clone the skills to a scratch folder as `../ticket-loop/README.md` shows, then:

```bash
cd docs/flows/carehub-staff-handoff
TLA2TOOLS=$HOME/.dsh/tools/tla2tools.jar JAVA=$(command -v java) \
  sh /tmp/plugins/pstack/skills/flow-promises/scripts/check staff_handoff.qnt --view view.mts --out "$(mktemp -d)/out"
```

The check exits 1 while any promise breaks; it rewrites `staff_handoff.mmd` and `.svg`. To draw the full chart again, compile the model (`quint compile --target tlaplus --main staff_handoff`), dump TLC's state graph with no promises in the config (`bare.cfg`: `INIT q_init` / `NEXT q_step`), then merge it:

```bash
java -cp tla2tools.jar tlc2.TLC -workers 1 -dump dot,actionlabels graph staff_handoff.tla -config bare.cfg
node ../ticket-loop/merge-chart.mjs graph.dot view-full.mts staff_handoff-full.mmd \
  --breaks "P1=Bot wrote while staff held the chat" --breaks "P2=Bot replied from a cancelled question" \
  --breaks "P3=Bot answering, customer left unanswered" --breaks "P4=Bot left the customer to staff after Hand back" \
  --breaks "P5=Needs staff, reply due, the bot answers"
node /tmp/plugins/pstack/skills/flow-promises/scripts/render.mjs staff_handoff-full.mmd staff_handoff-full.svg
```

The replay tests, from hackathon's `services/carehub-inbox` with a migrated test database:

```bash
TEST_DATABASE_URL=postgres://… npx vitest run test/staff-handoff-replay.test.ts
```
