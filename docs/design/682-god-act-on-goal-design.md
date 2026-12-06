# GOD acts on the owner's goal instead of saying "I can't" (#682)

GOD's front desk gets a goal-first paragraph and two worked examples in its SOUL, a system prompt that names its hands (the dispatcher and the workers) instead of "You have no shell", the dispatcher verbs its SOUL already names, denials that say who can act, and a code guard against messages that start workers by accident. A dead waiting page comes back through a new plain-code dispatcher step (`dispatch pages`), run by the tick and by GOD on the owner's word. A new replay bench kind, `act`, plays three of the owner's real requests against GOD's prompt and model and decides whether Haiku stays. Decisions: ADR 0030. Research: `docs/research/god-act-on-goal-261207.md`. Visual: `docs/design/682-god-act-on-goal-visual.html`.

## Terms

- **Front desk**: GOD's chat with the owner: a Pi session (Haiku 5.5, low thinking today) with six tools (orca, gh, dispatch, relay_report, wiki, router_log) and no shell. Avoid: GOD bot, router.
- **Waiting page**: a page in the owner's Chrome that waits on his answer (grill page, review page, one-question page), served on localhost by some process. Avoid: site, server.
- **Dead page**: a waiting page whose address no longer answers because the process serving it stopped. Avoid: broken site.
- **Hand off**: give the part of a goal GOD cannot do itself, with the facts it read, to the part of the system that can (the dispatcher, a live worker, a new step:grill issue), and say so. Avoid: escalate, give up.

## Why

Owner, GOD chat, 7 Dec 2026: "btw `I can't restart those servers` I expect some request of mine, you should've fan out to projects or to sessions accross projects. you should've been able to give judgement and do this. can you spawn a worker to fix GOD bot behavior? do we need another rule? or how can we prompt engineer that the GOD bot should understand the requirement & act smartly?"

What happened (transcript `~/.pi/agent/sessions/--Users-vietthangvunguyen-.orca-bots-god--/2026-12-06T06-32-43-717Z_01a24a0e-09c5-73fc-892c-a8b656b60a70.jsonl`): GOD read one item, said "I can't restart those servers: I have no shell", offered three options, then sent one message to the first worker of 22 tasks without checking which were alive. 16 were delivered, 2 started new workers by accident (ctx_356c9cc82186, ctx_188c754622f9), 2 were refused because the worker's workspace was removed, 2 because the Run was fenced. Nothing was handed to the dispatcher.

## Locked decisions

### 1. The goal is the outcome (q1)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Every waiting page reachable again; report per page: back / coming back (who) / blocked (why)** | good | good | mixed | mixed |
| B. A diagnosis list; the owner decides | mixed | good | good | good |
| C. File one ticket and stop | poor | mixed | good | good |

**A.** The goal behind "the pages are dead" is to answer them. B loses because the owner ends with a list, not pages; C because today's pages stay dead. A's risk (a restart starting a worker) is held by the dispatcher doing restarts (decision 3) and the guard (decision 7).

### 2. Goals and context, not a reply rule (q2)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. SOUL paragraph + worked examples + tool fixes (SOUL and verbs agree, denials name who can act)** | good | good | mixed | good |
| B. Code check: a "can't" reply without fact-reading calls is sent back once | mixed | mixed | good | mixed |
| C. Prompt only, no tool changes | mixed | poor | mixed | good |

**A**, per the owner's 6 Dec rule (judgement over rules). B is the fallback if the `act` bench fails on both models. C loses because the transcript shows the prompt sent GOD to verbs its tool refuses.

### 3. A dead page comes back through plain code (q3)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Dispatcher `pages` step: check every waiting page, restart a dead one from its saved session, reopen in Chrome in the background; tick and GOD both run it** | good | good | good | good |
| B. GOD asks each live worker to re-serve | mixed | mixed | mixed | mixed |
| C. Tick only | good | good | good | mixed |

**A.** The session folder holds the whole page state, so code can serve it again without waking a model. B loses because a message to a finished worker starts a new worker; C because the owner could not ask for it.

### 4. GOD gets the verbs its SOUL names (q4)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Allow sessions, route, session, file-change, pages next to today's six; gates, approve, merge, tick stay refused** | good | good | mixed | good |
| B. Take them out of SOUL; intake does all routing | mixed | mixed | good | good |

**A.** The verbs were written for GOD; the refusal is a leftover of the #594 cut-over allow-list. `session` starts a worker, but through the dispatcher.

### 5. The wording (q5)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. The paragraph below, two worked examples, the new SYSTEM.md opening line, denials that name the next move** | good | good | mixed | good |
| B. Paragraph and denials, no examples | mixed | mixed | mixed | good |

**A.** The examples stay only while the bench shows they help (B's condition).

### 6. The `act` bench decides, Haiku first (q6)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. New bench kind `act`: 3 owner requests, scripted tool answers, 5 runs each, pass 4/5; Haiku first, Sonnet if it fails, the switch filed as a ticket with both scores** | good | good | good | mixed |
| B. One-off manual chat check | mixed | mixed | mixed | good |
| C. Move to Sonnet now | good | mixed | mixed | poor |

**A.**

### 7. GOD's orca tool refuses a send to a finished worker (q7)

| Option | UX | Correct | Risk | Cost |
| --- | --- | --- | --- | --- |
| **A. Code: `orchestration send --to dispatch:<id>` checks worker-show; a finished worker is refused with the next move** | good | good | good | good |
| B. Prompt only | mixed | mixed | poor | good |

**A.** It is a hard rule (no doubled sessions) and a readable fact.

## The prompt change (exact text)

`god/SOUL.md`, inserted after the goals paragraph, before the first bullet:

> **Act on the goal.** When the owner asks for something, find the outcome he wants (pages he can answer, an idea in the right design session, a fact across every project) and work to that, not to the first step. Before you say you can't, read the facts your tools give: `dispatch status`, `bot item show` for each item it is about, `orchestration worker-show` for each worker, `dispatch sessions --open`. What you cannot do yourself, hand off and say so: a dead page to `dispatch pages --restart`, a change or a fix to a step:grill issue (`dispatch route` / `file-change`), a walkthrough to `dispatch session`, a live worker's own work by a message to it. Stop only for what is his: scope, money, production, his two gates. Report per thing: done, handed off to whom, or blocked and why. "I can't" is a report only when no part of the system can do it, and it names what you tried.

Two worked examples appended to the existing list:

> 5. "The pages are dead." `dispatch pages` lists every waiting page and whether it answers. Run `dispatch pages --restart`; for a page it could not bring back, read its item and worker (`bot item show`, `orchestration worker-show`) and route the task to the dispatcher. Tell him: "12 pages back, 2 coming back (carehub#1135: the dispatcher restarts its design session), 1 blocked (braise-ai#6: its Run is fenced, filed software-factory#NNN)."
> 6. "Spawn a worker to fix GOD's behaviour." You never start workers: `dispatch route ... --to new`, then `file-change`. Tell him: "Filed as software-factory#NNN; the dispatcher starts its design session now."

`god/SYSTEM.md`: the first line "You have no shell and you never read or change code." becomes "Your hands are the dispatcher and the workers: you act through them, and you never read or change code yourself."

Denials (`god/router/tools.mjs`): each message ends with who can do it and the call to make, e.g. `dispatch tick is not available to the front desk: the dispatcher's loop runs it every minute; to bring back dead pages run dispatch pages --restart.`

## Interfaces and seams

```text
bin/dispatch pages [--restart] [--task <owner/repo#n>]
  # one JSON line per waiting page:
  {"task": "Braise-Lab/carehub#1135", "kind": "grill|review|ask", "url": "...", "machine": "local|brother-vm",
   "state": "alive|dead|restarted|failed", "why": "..."}
```

```python
# dispatcher/pages.py (new section; the module already holds review-page fetch)
def waiting(state: Path, tasks) -> list[Page]: ...          # from task artifacts grill-page/grill-session, review-serve sessions, ask-serve
def alive(page: Page, timeout: float = 2.0) -> bool: ...    # an HTTP GET on the page url (through the tunnel for brother-vm)
def restart(state: Path, page: Page) -> Page: ...           # grill: reviewsession.start_server(session) on its machine (ssh for brother-vm) + focus.tunnel;
                                                            # review: review-serve; ask: askpage.ensure_server; then focus.open_in_chrome (background)
```

```js
// god/router/tools.mjs
export const DISPATCH_VERBS = ['status', 'reply', 'adopt', 'state', 'post-cards', 'event',
                               'sessions', 'route', 'session', 'file-change', 'pages']
export function deniedDispatch(args) // message names who can act and the call to make
export async function guardSend(args, workerState) // orchestration send --to dispatch:<id>: refused when the worker is not live
```

```text
benchmarks/replay.jsonl, kind "act":
{"id": "act:pages-dead", "kind": "act", "request": "<owner's words>", "tools": {"<tool call key>": "<recorded answer>"},
 "pass": {"reads": ["dispatch status", "bot item show"], "hands_off": ["dispatch pages --restart"],
          "never": ["orchestration send to a finished worker", "reply contains 'I can't' before any read"], "report": "per page"}, "runs": 5, "need": 4}
dispatcher/bench.py: an act case runs GOD's SOUL+SYSTEM+model at the pinned commit with a scripted tool loop (no real sends).
```

## Tickets (medium-large: three seams, each fits one fresh session)

1. **Dispatcher `pages` step** (blocked by nothing): `dispatch pages [--restart]`, the tick runs it, Mac and brother-vm. Verification: a formal model with `/statechart` (page: alive, dead, restarting, back, failed; tick and GOD both triggering; a restart never starts a worker, never two servers for one session), because concurrent triggers and retries are where a bug costs a doubled session; plus a test that kills a grill server and sees it back.
2. **`act` bench kind** (blocked by nothing): the three cases from the 7 Dec and 6 Dec transcripts, scripted tools, pass^k scoring, `bench run --kind act`. Verification: tests on the scorer (a recorded 7 Dec transcript must fail, a hand-written good one must pass).
3. **GOD prompt and tools** (blocked by 1 and 2): SOUL paragraph and examples, SYSTEM line, verbs, denials, the send guard; install to `~/.orca/bots/god`. Verification: `bench compare` with the `act` cases on Haiku (4/5 each); if it fails, the same on Sonnet and a ticket for the switch with both scores. A user-level run: the owner's three requests typed in GOD's chat once after install.

## Test plan

- `tests/test_dispatch_pages.py`: waiting pages read from artifacts; dead detected; restart calls the right server per kind; brother-vm via ssh (faked); a live page is left alone; restart is idempotent.
- statechart model of the pages step, TLC clean; its paths become tests.
- `tests/test_god_tools.mjs`: new verbs allowed; gates still refused; each denial names a next move; the send guard refuses a finished worker and allows a live one.
- `tests/test_bench.py`: `act` case loading and scoring; the 7 Dec transcript scores as a fail.
- `bench compare --task ThangVuNguyenViet/software-factory#<ticket 3>` on Haiku.

## Out of scope

- Restarting today's dead pages by hand (the issue: "Do not start a worker for the restart itself").
- Why worker workspaces were removed before their work merged (owner's follow-up question in the same chat; its own task).
- The fenced-Run refusals (#625 covers the Run binding).
- The reply check in code (decision 2 B) unless the bench fails on both models.

## Verified facts

- `god/SOUL.md` names `dispatch sessions --open`, `route`, `session`, `file-change`; `god/router/tools.mjs` `DISPATCH_VERBS` allows only status, reply, adopt, state, post-cards, event. The installed copies in `~/.orca/bots/god` match the repo.
- `god/SYSTEM.md` opens "You have no shell".
- `god/settings.json`: claude-haiku-5-5, thinking low; the 7 Dec turns all ran on it.
- `dispatcher/bench.py` replays `route` and `ui` cases only.
- Grill pages are served by `grill-with-ui serve --detach` (`dispatcher/reviewsession.start_server` can start one from a session folder); ask pages by `askpage.ensure_server`; nothing checks a page's address.

## Risks

- Haiku may still stop early; the bench shows it and decision 6 names the fallback.
- A restarted grill page whose design session has ended takes answers no one reads; the pages step must say so ("page back, session ended: answers wait for a resume").
- New verbs widen what GOD can start (`session`); still through the dispatcher.

## Deferred

None.

## Open threads

- Owner's follow-up in the GOD chat: why worker workspaces were removed before their work merged. Not part of this grill.
