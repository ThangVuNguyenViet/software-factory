# The ticket loop, checked

A model of one ticket going through the ticket loop and the ship review, with the owner, the sessions, GitHub and the Mac acting in any order. TLC checks it against the promises the owner picked on 2026-11-11 (ticket 472, issue #4). It follows bkase's `flow-promises` skill, a fork of pstack's `/statechart`. It was written against hackathon at `00eb4da13` (`.claude/skills/ticket-loop/`, `scripts/ship/verdict-server.py`, `.github/workflows/ticket-loop.yml`, `ship-reviewed.yml`) and against this repo's `bin/ship`. Once the loop moves here as `loop/loop.yaml`, the model should be checked against that version.

![The ticket loop, every model state merged into what the owner sees](ticket_loop-full.svg)

## The promises

| # | The promise (owner's words) | Holds? | Shortest path TLC found |
|---|---|---|---|
| P1 | A ticket starts only after your `start <n>` (or an Accept naming it), or by autostart within `max_running`. | **Breaks** | Ticket queued → you press Accept on another page (the loop has room, so it writes a start task) → a session reads the start task → other tickets fill the room → the session makes the worktree and starts, with the room full. |
| P2 | Nothing merges into main except the commit the review page showed. | **Breaks** | You type `start <n>` → a session reads the task → it makes the worktree and starts → the thread publishes the review page → a commit is pushed after the page → you press Merge on GitHub: the new commit merges. `ship/reviewed` only warns on these private repos (no GitHub Pro). `ship` itself refuses (`--match-head-commit`), but Merge on GitHub bypasses it. Seen for real: hackathon PRs 544 and 550 ("It merged `b91ec74d9`, not the reviewed `e052c70eb`"). |
| P3 | One event never starts or proposes the same ticket twice. | Holds | Two events can each write a start task, and two sessions can take it, but git refuses a second worktree on `loop/<repo>/<n>`, so the second session stops. |
| P4 | Every thread that finishes leaves an entry in `needs-review.md`: a page to ship, a question for you, or a line saying it stopped short. | **Breaks** | You type `start <n>` → … → the session makes the worktree and starts → the thread stops short (gives up, hits a limit, crashes) → the Mac wakes and runs the loop as often as it likes: the ticket stays under "Running now" forever, worded the same as a ticket still being built. A Project thread fires no event when it ends (`--event done` comes only from `launch.py` workers, and `autostart.launch` is off). |
| P5 | Two events that arrive together never lose a line of `plans/reports/loop/events.jsonl`. | **Breaks** | Same steps as P2 up to the page → the PR's CI result arrives, a commit is pushed and CI arrives again, you press Merge: three events reach the `ticket-loop` concurrency group while one run is in progress. GitHub keeps one pending run and cancels the one before it, which never logs its line. Seen for real: 93 of the last 200 hackathon `Ticket loop` runs were cancelled, 21 of them merges. On 2026-11-10 at 10:42–10:43, the merges of PRs 552, 551, 547 and 367 were all cancelled, and `events.jsonl` has no line for any of them. |
| P6 | Your `start <n>` is never dropped before a session picks it up. | **Breaks** | Ticket queued → you type `start <n>` (`run_loop.py --start` writes `dispatch.json` with your start task) → other tickets fill the room → you press Accept on another page (or any event runs the loop): `dispatch.py` rewrites `dispatch.json` from the room alone, and your start task is gone. `verdict-server.py accept` and `run_loop.py --start` run outside `on_github.py`'s lock. |

`NoDeadlock` holds too. TLC visited 6,024 states.

Each broken path is replayed against the real scripts in hackathon's `.claude/skills/ticket-loop/scripts/test_loop.py` (class `Replay`), one step per action, and each reproduces. They are expected failures until a fix lands; then unittest reports an unexpected success, and the marker comes off.

## What the model leaves out

- Other tickets appear only as the room filling and freeing (`max_running`) and as other events. Blockers, stacking, lanes, `propose` and the eligibility check are left out.
- One branch gets at most two commits after the first, and there are at most two other events, so TLC ends. P5 needs three events within one run, and the model reaches that.
- Housekeeping and `after_merge.py`'s worktree removal are left out; they decide no promise.
- A thread that asks you a question is modelled as labelling its issue, which is an `issues` event.

## Files

- `ticket_loop.qnt`: the model. One variable per thing the owner sees, one action per event or actor.
- `ticket_loop.cfg`: the promises TLC checks. `view.mts`: the words on each state and arrow.
- `ticket_loop.mmd` / `.svg`: the check's own chart, drawn by `/statechart`. It shows only the bug paths, because the model has more than 500 states.
- `ticket_loop-full.mmd` / `.svg`: every state and step, merged into what the owner sees (flow-promises step 5), drawn by `merge-chart.mjs` from TLC's full state graph. Merges: "Handed to a session" covers any number of sessions holding the task, the room full or not, and the Mac awake or asleep. Every state is labelled by the ticket and its page alone, so the runner's queue, the lost-line count and the Mac's sleep are not drawn. A step that keeps the label is not drawn.

## Run by the statechart skill

Owner, 2026-11-12: the chart and the paths come from pstack's statechart skill (github.com/michael-denyer/pstack-claude, `skills/statechart`, installed on the Mac as `~/.agents/skills/statechart`). The skill reads TLA+, and Quint compiles this model to TLA+ (`quint compile --target tlaplus`), so the skill runs on it directly:

```bash
TLA2TOOLS=$HOME/.dsh/tools/tla2tools.jar JAVA=$(command -v java) \
  ~/.agents/skills/statechart/scripts/statechart ticket_loop.tla --config ticket_loop.cfg --view view.mts --out "$(mktemp -d)/out"
```

Its `report.md` and `chart.mmd` are byte for byte what the flow-promises `check` wrote, which runs the bkase fork of the same skill (checked on 2026-11-12 with Apalache's `Apalache.tla` and `Variants.tla` beside the spec). Hackathon keeps that report as `.claude/skills/ticket-loop/statechart/promises-report.md`. Its replay tests read each shortest path from that report and play it step by step. The skill also draws the loop's own chart from `loop.yaml` (`scripts/statechart.py --write`).

## Check it again

Needs Java 21 or later and Node 22.18 or later. Quint 0.33.0 comes through npx, and the TLC jar is the `/statechart` skill's (`~/.dsh/tools/tla2tools.jar` here). Clone the skills to a scratch folder, outside the repo:

```bash
git clone --depth 1 --filter=blob:none --sparse https://github.com/bkase/plugins.git /tmp/plugins
git -C /tmp/plugins sparse-checkout set --no-cone pstack/skills/flow-promises pstack/skills/statechart   # at 6f35f6ae6
cd docs/flows/ticket-loop
TLA2TOOLS=$HOME/.dsh/tools/tla2tools.jar JAVA=$(command -v java) \
  sh /tmp/plugins/pstack/skills/flow-promises/scripts/check ticket_loop.qnt --view view.mts --out "$(mktemp -d)/out"
```

The check exits 1 while any promise breaks; it rewrites `ticket_loop.mmd` and `.svg`. To draw the full chart again, dump TLC's state graph from the compiled model with no promises in its config, then merge it:

```bash
java -cp tla2tools.jar tlc2.TLC -workers 1 -dump dot,actionlabels graph ticket_loop.tla -config bare.cfg   # bare.cfg: INIT q_init / NEXT q_step
node merge-chart.mjs graph.dot view.mts ticket_loop-full.mmd --breaks "P1=Ticket being built" --breaks "P2=Merged a commit the page never showed" \
  --breaks "P4=Thread stopped before a review page" --breaks "P6=Ticket queued"
node /tmp/plugins/pstack/skills/flow-promises/scripts/render.mjs ticket_loop-full.mmd ticket_loop-full.svg
```

P5 breaks in the runner's queue, which no chart state shows, so the full chart marks only P1, P2, P4 and P6.
