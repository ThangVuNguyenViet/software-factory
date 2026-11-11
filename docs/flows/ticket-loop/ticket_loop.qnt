// The ticket loop and the ship flow, as the owner sees them: one ticket, its thread, its review page and its merge, with the events
// that wake the loop arriving in any order, together, or while the Mac sleeps.
//
// Read from hackathon at 00eb4da13: .claude/skills/ticket-loop/loop.yaml and scripts/ (run_loop.py, dispatch.py, loop.py, on_github.py,
// launch.py), scripts/ship/verdict-server.py, .github/workflows/ticket-loop.yml and ship-reviewed.yml, and software-factory's bin/ship.
// Other tickets appear only as the loop's room (autostart.max_running) filling and freeing, and as other events.
module ticket_loop {
  // The ticket as its issue and thread show it: ready to start, being built, its thread asked you a question (needs-info or
  // ready-for-human), its thread ended with no page and no question, a review page waiting, or merged.
  var ticket: str
  // You answered `start <n>`: typed (run_loop.py --start), or by pressing Accept on a page that names it.
  var youAsked: bool
  // plans/reports/loop/dispatch.json holds a `start` task for this ticket.
  var dispatched: bool
  // Sessions that read that task and have not yet made the ticket's worktree (branch loop/<repo>/<n>).
  var taking: int
  // How many threads started the ticket, whether its last start came from your answer, and whether the room was full then.
  var starts: int
  var startedByYou: bool
  var fullAtStart: bool
  // The branch's head commit, the commit the review page shows, the commit that merged (0: none).
  var branchHead: int
  var pageCommit: int
  var mergedCommit: int
  // What plans/reports/loop/needs-review.md says about this ticket, as of the loop's last run.
  var list: str
  // GitHub's concurrency group `ticket-loop` for the runner on the Mac: one run in progress (or waiting for the Mac), one pending.
  var ghRunning: bool
  var ghPending: bool
  // Events whose pending run GitHub cancelled to queue a newer one: their lines never reach plans/reports/loop/events.jsonl.
  var lost: int
  // The Mac is awake, so its runner takes jobs.
  var awake: bool
  // Other tickets' loop worktrees use up the room.
  var roomFull: bool
  // Other events: other PRs' CI, issue changes, Accept on pages that name no ticket. Bounded so TLC ends.
  var others: int

  pure val MaxOthers = 2
  pure val MaxHead = 2

  // sweep.py and dispatch.py: an open, unassigned ticket with no blocker gets a start task while the room has space.
  pure def autostart(t: str, full: bool): bool = t == "ready" and not(full)
  // needs_review.py (loop.review_list): a loop worktree of an open ticket is listed under "Running now", whether or not its thread works;
  // a ticket labelled needs-info or ready-for-human is listed under "Waiting on you".
  pure def listed(t: str): str =
    if (t == "ready") "Ready to start"
    else if (t == "building" or t == "stopped") "Running now"
    else if (t == "asking") "Waiting on you"
    else if (t == "page") "Ship?"
    else "Nothing"

  action init = all {
    ticket' = "ready", youAsked' = false, dispatched' = false, taking' = 0, starts' = 0, startedByYou' = false, fullAtStart' = false,
    branchHead' = 0, pageCommit' = 0, mergedCommit' = 0, list' = "Ready to start",
    ghRunning' = false, ghPending' = false, lost' = 0, awake' = true, roomFull' = false, others' = 0,
  }

  // You type `start <n>`: the thread runs run_loop.py --start, which rewrites dispatch.json with a start task for just this ticket.
  // It runs on the Mac, outside the runner's lock.
  action YouTypeStart = all {
    ticket == "ready", not(youAsked),
    youAsked' = true, dispatched' = true,
    ticket' = ticket, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // You press Accept on a page that names the ticket: verdict-server.py appends the click to events.jsonl, then runs run_loop.py --start.
  action YouPressAcceptNamingIt = all {
    ticket == "ready", not(youAsked),
    youAsked' = true, dispatched' = true,
    ticket' = ticket, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // You press Accept on a page that names no ticket: verdict-server.py logs the click and runs the loop's `accept` event on the Mac,
  // outside the runner's lock. Its dispatch step rewrites dispatch.json from the room alone.
  action YouPressAccept = all {
    others < MaxOthers,
    others' = others + 1,
    dispatched' = autostart(ticket, roomFull), list' = listed(ticket),
    ticket' = ticket, youAsked' = youAsked, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull,
  }

  // A session (a Project thread the coordinator starts) reads the start task in dispatch.json and begins: read, claim the issue.
  action ASessionTakesTheTask = all {
    dispatched, taking < 2,
    taking' = taking + 1,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // The session makes the worktree on branch loop/<repo>/<n> and starts building. Nothing checks the room again here.
  action TheSessionStartsIt = all {
    taking > 0, ticket == "ready",
    taking' = taking - 1, ticket' = "building", starts' = starts + 1, startedByYou' = youAsked, fullAtStart' = roomFull, branchHead' = 1,
    youAsked' = youAsked, dispatched' = dispatched, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // A second session finds the branch loop/<repo>/<n> taken: git refuses a second worktree on it, so it stops.
  action GitRefusesASecondWorktree = all {
    taking > 0, ticket != "ready",
    taking' = taking - 1,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // The thread reaches the ship page: the PR opens at the head commit, its review shows that commit, and the PR's CI result
  // reaches the concurrency group, which runs it, holds it pending, or cancels the pending run to hold this one.
  action TheThreadPublishesThePage = all {
    ticket == "building",
    ticket' = "page", pageCommit' = branchHead,
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, mergedCommit' = mergedCommit, list' = list, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // The thread needs your decision: it labels the issue ready-for-human or needs-info, which is an `issues` event for the loop.
  action TheThreadAsksYou = all {
    ticket == "building",
    ticket' = "asking",
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list, awake' = awake, roomFull' = roomFull,
    others' = others,
  }

  // The thread ends before a page with no question: it gave up, hit a limit or crashed. A Project thread fires no event when it ends
  // (launch.py's `--event done` comes only from workers it launched, and autostart.launch is off).
  action TheThreadStopsShort = all {
    ticket == "building",
    ticket' = "stopped",
    youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // A commit is pushed to the branch after the review page was made. ship-reviewed.yml marks it pending; the PR's CI runs again.
  action ANewCommitIsPushed = all {
    ticket == "page", branchHead < MaxHead,
    branchHead' = branchHead + 1,
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list, awake' = awake, roomFull' = roomFull,
    others' = others,
  }

  // You press Merge on the PR. ship/reviewed only warns on these private repositories (no GitHub Pro), so the PR's head merges.
  action YouPressMergeOnGitHub = all {
    ticket == "page",
    ticket' = "merged", mergedCommit' = branchHead,
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, list' = list, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // You answer `ship` (typed, or verdict-server.py --merge): `ship merge` merges only the approved commit (gh pr merge
  // --match-head-commit), then runs the loop's `ship` event on the Mac. GitHub also sends the merge to the runner.
  action YouShipThePage = all {
    ticket == "page", branchHead == pageCommit,
    ticket' = "merged", mergedCommit' = pageCommit,
    dispatched' = autostart("merged", roomFull), list' = listed("merged"),
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    youAsked' = youAsked, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // You answer `ship` on a page whose commit is no longer the branch's head: `ship` refuses and nothing merges.
  action YourShipIsRefused = all {
    ticket == "page", branchHead != pageCommit,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, roomFull' = roomFull, others' = others,
  }

  // Another PR's CI finishes or another issue changes: one more run for the concurrency group.
  action AnotherEventArrives = all {
    others < MaxOthers,
    others' = others + 1,
    ghRunning' = true, ghPending' = ghRunning, lost' = lost + (if (ghPending) 1 else 0),
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    awake' = awake, roomFull' = roomFull,
  }

  // The Mac's runner runs the job: on_github.py logs the event to events.jsonl and runs the loop (housekeep, sweep, list, dispatch),
  // which rewrites needs-review.md and dispatch.json. The pending run, if any, moves up.
  action TheRunnerRunsTheLoop = all {
    awake, ghRunning,
    dispatched' = autostart(ticket, roomFull), list' = listed(ticket),
    ghRunning' = ghPending, ghPending' = false,
    ticket' = ticket, youAsked' = youAsked, taking' = taking, starts' = starts, startedByYou' = startedByYou, fullAtStart' = fullAtStart,
    branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, lost' = lost, awake' = awake, roomFull' = roomFull,
    others' = others,
  }

  action TheMacSleeps = all {
    awake,
    awake' = false,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, roomFull' = roomFull, others' = others,
  }

  action TheMacWakes = all {
    not(awake),
    awake' = true,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, roomFull' = roomFull, others' = others,
  }

  action TheRoomFills = all {
    not(roomFull),
    roomFull' = true,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, others' = others,
  }

  action TheRoomFrees = all {
    roomFull,
    roomFull' = false,
    ticket' = ticket, youAsked' = youAsked, dispatched' = dispatched, taking' = taking, starts' = starts, startedByYou' = startedByYou,
    fullAtStart' = fullAtStart, branchHead' = branchHead, pageCommit' = pageCommit, mergedCommit' = mergedCommit, list' = list,
    ghRunning' = ghRunning, ghPending' = ghPending, lost' = lost, awake' = awake, others' = others,
  }

  action step = any {
    YouTypeStart, YouPressAcceptNamingIt, YouPressAccept, ASessionTakesTheTask, TheSessionStartsIt, GitRefusesASecondWorktree,
    TheThreadPublishesThePage, TheThreadAsksYou, TheThreadStopsShort, ANewCommitIsPushed, YouPressMergeOnGitHub, YouShipThePage,
    YourShipIsRefused, AnotherEventArrives, TheRunnerRunsTheLoop, TheMacSleeps, TheMacWakes, TheRoomFills, TheRoomFrees,
  }

  val vars = (ticket, youAsked, dispatched, taking, starts, startedByYou, fullAtStart, branchHead, pageCommit, mergedCommit, list,
              ghRunning, ghPending, lost, awake, roomFull, others)

  // The promises, as the owner picked them on 2026-11-11.

  /// P1. A ticket starts only after your `start <n>` (or an Accept naming it), or by autostart within max_running.
  val P1StartsOnlyWhenAskedOrWithinRoom = starts > 0 implies (startedByYou or not(fullAtStart))

  /// P2. Nothing merges into main except the commit the review page showed.
  val P2OnlyTheReviewedCommitMerges = mergedCommit != 0 implies mergedCommit == pageCommit

  /// P3. One event never starts or proposes the same ticket twice.
  val P3NeverStartedTwice = starts <= 1

  /// P4. Every thread that finishes leaves an entry in needs-review.md: a page to ship, a question for you, or a line saying it stopped short.
  temporal P4AFinishedThreadIsListed =
    (weakFair(TheRunnerRunsTheLoop, vars) and weakFair(TheMacWakes, vars))
      implies always(ticket == "stopped" implies eventually(list == "Stopped short"))

  /// P5. Two events that arrive together never lose a line of plans/reports/loop/events.jsonl.
  val P5NoEventLineIsLost = lost == 0

  /// P6. Your `start <n>` is never dropped before a session picks it up.
  val P6YourStartIsKept = (youAsked and ticket == "ready" and taking == 0) implies dispatched
}
