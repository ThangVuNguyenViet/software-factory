# Profiles spike: an sf-ticket skeleton in an isolated Pane (sf#286, 2026-11-19)

Ticket: https://github.com/ThangVuNguyenViet/software-factory/issues/286 (parent #248, sections "Engine: Pane profiles" and
"Unknowns the profiles spike must settle"). Earlier spike: [research-261119-pane-spike-250.md](research-261119-pane-spike-250.md).

All of this ran on Pane 2.4.243 (Agent Farm 0.2.34, greenfield 0.0.46); the harness records the version it ran on. Every run used its own headless daemon, with its own
`PANE_DIR` and `HOME` in a throwaway folder. None of it touched the owner's Pane data, Sessions or approvals: `~/.pane/sessions.db`
and `~/.pane/config.json` kept the same mtimes before and after (`1795071553`, `1795070794`), and nothing was written to `~/.pane/profiles`.
The owner's Pane app stayed open throughout. The isolated daemons ran beside it, because the daemon's socket is keyed by `PANE_DIR`
(`/tmp/pane-daemon-501-<hash>/daemon.sock`). Agent steps used a fake agent CLI.

The one real agent call was a planned check of three parallel `runpane ask` calls on claude-haiku-5-5, which cost $0.0045.
One unplanned call also happened, covered under question 6.

## Summary

| Unknown | Answer |
| --- | --- |
| Overlay replaces greenfield's whole flow and still validates | **Yes.** `null` every greenfield step, keep its agents. Any step id you reuse keeps greenfield's place in the file, and that place decides which edges count as loops, so give every step a new id. |
| Run continues under the headless daemon with the app closed | **Yes, for a `PANE_DIR` that only a headless daemon serves.** Its runs live in `<PANE_DIR>/sessions/<id>/profile-runs/<run>.json` and resume after the daemon is stopped (SIGTERM) or killed (SIGKILL); a waiting card is re-posted with a **new id**. Not tested: the owner's own `~/.pane` handed from the quit app to `runpane install daemon` ([#287](https://github.com/ThangVuNguyenViet/software-factory/issues/287) sets that up). |
| Run pinned to the version it started with | **No.** The run stores `profileVersion: 1.0.0`, but its next step ran v2's command once the file was replaced. Pane reads the file live. |
| `ask` with `next` takes a long typed reply | **Yes.** A 60-line, 5,801-character reply is stored whole in the run's `history[].answer` and reaches the next brief in full, but **with its newlines turned into spaces**. |
| Loop limit per edge | **No.** `loop_limit` is profile-wide. On a step it fails validation (`UNKNOWN_KEY`). Pane counts each edge separately against the one limit, and "Go again" sets that edge's count back to 1. |
| Parallel `runpane ask` inside one `run:` step | **Yes.** Three asks overlap and each answer comes back. An ask is read-only (`--tools=Read,Grep,Glob`), so the *step* writes each answer to a file; the reviewer can't. |
| `run:` output reaches the next agent's brief | **No.** The brief gets only "`<title>` exited with `<code>`." A command step can't `runpane report` (refused). Agent and command tabs share `PANE_SCRATCH_DIR`, so a step writes its output there and the next goal names the file. An agent's `--summary-file` does reach the next brief. |
| `runpane lock` holds across Panes | **Only within one Session.** A lock taken inside a `run:` step is Session-scoped: it holds against the Session's other Panes while the step runs and is released when the step's tab exits. Two Sessions don't exclude each other. A lock taken outside any Pane is global and doesn't exclude a Session's lock of the same name. |
| Launch into an existing Session on a named branch | **Session: yes** (`--session <id>`), but every launch opens a **new Pane**. **Branch: no flag.** The worktree branch is named `<profile>-<prompt slug>`. A first `run:` step can `git checkout -B <branch>`. |

Every question is answered below with the commands I ran and their output. `$ROOT` stands for the throwaway folder.

## The seam: an isolated Pane, a fake agent, one test

- `pane/testing/isolated_pane.py` starts `Pane --daemon-headless --pane-dir $ROOT/p` with `HOME=$ROOT/h` and turns on
  `profilesEnabled` and `autopilotEnabled` in that config only.
  - It installs profiles into `$ROOT/p/profiles`, adds fixture repos, launches runs, waits on run state from `runpane profiles runs`,
    and answers cards.
  - It stops the daemon's process group and deletes the folder afterwards.
- `pane/testing/fake-agent` is the agent CLI for every agent step (`--harness fake --command fake=<path>`).
  - It reads the brief Pane types into the tab, saves the brief and its environment, and writes a canned file into the worktree.
  - It reports the outcome the test scripted for that step with `runpane report --outcome … --summary-file …`.
- `pane/testing/fakebin/claude` stands in for `claude` behind `runpane ask`. It logs start and end times, so the test can see that
  the asks overlap.
- `tests/test_pane_sf_ticket_run.py` runs one sf-ticket run on a fixture repo, from survey to the Merge card to `ship`. It asserts
  only the steps, the one card answered `by: you`, and `ended`. It takes about 48 s. It is skipped where the Pane app isn't installed,
  because the run is Pane's to make.

```text
$ python3 -m unittest tests.test_pane_sf_ticket_run -v
test_a_ticket_goes_from_survey_to_the_owners_merge ... ok
Ran 1 test in 47.657s
OK
```

Six things the seam needs, all found by running it:

- **Short root.** Pane puts sockets under `PANE_DIR`, and a unix socket path is limited to about 104 bytes. A root in the scratchpad
  (about 160 characters) gave `listen EINVAL … pane-permissions-29560.sock`, so the harness uses `$PANE_SCRATCH_DIR` or `$TMPDIR`
  (`/var/folders/…/T/sfp-xxxx/p`).
- **Brief as one line.** Pane types the brief as a single line with no Enter at the end, so its newlines become spaces. The fake
  agent reads the tty in cbreak mode until the brief's last sentence, "Pane then starts the next step."
- **PATH rebuilt in tabs.** A tab's shell rebuilds `PATH` from the login profile, which puts the real `/usr/local/bin/claude` ahead
  of the daemon's `PATH`. `pane/steps/review-asks` therefore puts `$SF_PANE_PATH_PREFIX` first.
  - Before that fix, the first exploratory run started three real read-only `claude -p` calls. I killed them within seconds, before
    they wrote anything.
  - Tabs do inherit the daemon's other variables (`SOFTWARE_FACTORY`, `SF_*`). `PANE_DIR`, `HOME` and `PANE_RUNPANE_BIN` point at
    the isolated copies.
- **Answering cards.** runpane has no command for the person's answer. `runpane autopilot answer` takes only Autopilot's callers
  (`AUTOPILOT_ONLY` otherwise), so the harness calls it with `PANE_PANEL_ID=__autopilot_panel_sf-pane-test`. That is Pane's own
  marker for Autopilot (`shared/autopilot`), turned on only in the isolated config. The run records the answer `by: you`.
- **No CLI to stop a run.** There is no `runpane profiles stop`, so a stuck run is stopped by stopping the daemon.
- **Our skills.** An agent's `skills:` must be installed, or the profile is invalid (`SKILL_MISSING`). Pane looks in
  `<PANE_DIR>/profiles/skills/<name>/SKILL.md` and in Agent Farm's plugins, not in `<PANE_DIR>/skills`:

  ```text
  spike-skills (implementer skills [tdd, diagnosing-bugs]): False SKILL_MISSING "diagnosing-bugs … is not installed."
  with <PANE_DIR>/skills/diagnosing-bugs/SKILL.md:          False SKILL_MISSING
  with <PANE_DIR>/profiles/skills/diagnosing-bugs/SKILL.md: True []
  ```

## 1. An overlay on greenfield replacing its whole flow

`pane/profiles/sf-ticket.profile.yaml` uses `extends: greenfield@^1.0`.
- It removes `planner`, `reviewer` and `orchestrator`, keeps `implementer` and `qa-lead`, and adds `code-reviewer`, which reads
  Agent Farm's `agents/claude-pr-reviewer`.
- It sets `null` on all ten of greenfield's steps, its `samples` for removed steps, and its example runs `A` and `B`.

The first version reused greenfield's ids `build`, `review`, `qa` and `unblock`, and it validated. But the merged flow kept them at
greenfield's place in the file (`mergeKeyed` keeps base keys first):

```text
valid True []
  build agent      [('pushed','preflight'), ('needs you','unblock')]
  unblock ask      → build
  review agent     [('approved','asks'), ('findings','build')]
  qa agent         [('passed','page'), ('issues','build')]
  survey command   [('clear','build'), ('blocked','end')]        ← survey now comes after build
  preflight …  gate [('green','review'), …]                       ← gate › green points "back" to review
```

Pane treats an edge as a loop when it points at a step at or before its own place in the file (`flowMachine.isLoopEdge`). With that
order, `survey › clear` and `gate › green` would count against the loop limit and pause a normal run. The fix is new ids for every
step: `implement`, `unblock-builder`, `code-review`, `try-it`. After that the order is the file's own and the profile is still valid:

```text
valid True []
  survey → implement → preflight → gate → code-review → asks → try-it → page → visual (Merge | Request changes) → ship
  loop edges: preflight › red, code-review › findings, try-it › issues, changes › answered (all to implement)
```

A launch ran the whole flow. That was run A: 23 steps, two review rounds and one Request changes, ending `ended` at `ship`.

## 2. Headless with the app closed, and restarts

An isolated daemon has no app for its `PANE_DIR`, and every run here moved under it alone. Run A reached the Merge card 69 s after
launch, with no window.

Restarts used `spike-pin`: an `ask` and then a command.

```text
### before stop          state asking, step first, card 4f1540ed…
$ kill -TERM -<daemon pgid>                         # stopped in 0.3 s
$ runpane profiles runs --json
{"ok": false, "error": {"code": "ENOENT", "message": "Could not connect to Pane daemon at /tmp/pane-daemon-501-…/daemon.sock …"}}
### run file while down  $ROOT/p/sessions/<id>/profile-runs/<run>.json: state asking, step first, card 6161fc4a…
$ Pane --daemon-headless --pane-dir $ROOT/p          # restarted
### after restart        state asking, step first, card 0c37d246…   same card: false
(answer "go")            state ended, history [first › go, second › exit 0]

$ kill -KILL <daemon pid>                           # a crash
### after crash restart  state asking, card 62c6a336…   same card: false
(answer "go")            state ended
```

- Runs survive both a stop and a crash.
- The card is posted again with a new id, and Pane's own quit had already closed the old one. Anything that answers or links a card
  (the loop's Stop card, the review page's link to the visual review card) has to read `wait.approvalId` from the run each time and
  never keep it.

## 3. Pinning

```text
$ cp spike-pin.v1.yaml $ROOT/p/profiles/spike-pin.profile.yaml   # second: echo v1-second > $SF_PANE_TRACE/pin.txt
$ runpane profiles launch spike-pin …                            # run adc44db0, profileVersion 1.0.0, at its card
$ cp spike-pin.v2.yaml $ROOT/p/profiles/spike-pin.profile.yaml   # second: echo v2-second …
$ runpane profiles list --json                                   # spike-pin 2.0.0
(answer "go")
### v1 run after the file became v2: profileVersion "1.0.0", state ended, [first › go, second › exit 0]
$ cat $SF_PANE_TRACE/pin.txt
v2-second
```

- A run follows whatever file is installed now, with no restart needed. `profileOf` reads the profile by name, and the stored
  `profileVersion` is only a label.
- A step id the new file lacks stops the run (`PROFILE_RUN_STEP_MISSING`).
- So installing a new sf-ticket or sf-idea while runs are active changes those runs mid-flight. Filed as a follow-up.

## 4. A long typed reply to an `ask` with `next`

Run A answered Request changes, then the `changes` ask (`next: implement`) with 60 lines of `Q-n:` answers. The reply was
5,801 characters (6,161 bytes) and included quotes, backticks, `$`, tabs and non-ASCII:

```text
long reply chars 5801 bytes 6161 lines 60
history answer chars 5801 equal True
implement brief chars 6803 contains Q-1 True contains Q-60 True newlines kept False
brief excerpt: Previous step: changes › answered: Q-1: answer 1 — keep the "greeting" in `src/greet.ts`; cost $5; naïve café ✓; it's a tab	here. Q-2: …
```

- The whole answer is kept in the run JSON and reaches the next brief, with `run.carry` carrying it into the first message.
- Only the line breaks are lost.
- The grill round should still ask the agent to read the answer from the run JSON or a file if structure matters. The brief is fine
  for `Q-n:` lines.

## 5. Loop limit per edge

```text
$ runpane profiles launch spike-loop-edge …        # answer: { ask: …, next: grill, loop_limit: 10 }
{"ok": false, "error": {"code": "PROFILE_NOT_LAUNCHABLE",
 "message": "spike-loop-edge can't launch: Step answer has \"loop_limit:\", which Pane doesn't read.",
 "next": "Fix its spelling or remove it. Step answer takes: ask, choices, next, title. …"}}
```

With `loop_limit: 2` at the top of `spike-loop` (grill `run:` → answer `ask` → grill):

```text
round 1: card ask   edgeCounts {}
round 2: card ask   edgeCounts {"answer › answered": 1}
round 3: card ask   edgeCounts {"answer › answered": 2}
(answer round 3)  → state paused, wait.card "loop", pending {from answer, took answered, to grill, summary "answers for round 3"}
(answer "Go again") → state asking, edgeCounts {"answer › answered": 1}
(answer round 4)  → edgeCounts {"answer › answered": 2}, next answer card
```

- The limit is one number for the profile, and Pane counts each loop edge separately against it.
- "Go again" carries the round's answer forward and resets that edge to 1, so the next pause comes `loop_limit` rounds later.
- For sf-idea's grill, this is the behaviour the spec allows: each round past the limit asks the owner to go on.
- A larger `loop_limit` raises every edge's limit, including sf-ticket's red-preflight loop. Keep the default 3 in sf-ticket and set
  sf-idea's own.

## 6. Parallel `runpane ask` inside one `run:` step

`pane/steps/review-asks` starts three `runpane ask --agent claude` calls in the background, waits for all three, and writes each
`--json` result to `$PANE_SCRATCH_DIR/asks/<name>.json`. With the fake `claude`, which sleeps 1 s, both rounds of run A overlapped
completely:

```text
code-review …  start 987.38  end 988.39   argv -p --output-format json --permission-mode default --strict-mcp-config --tools=Read,Grep,Glob
ui-review …    start 987.39  end 988.39
graphs …       start 987.43  end 988.43
$ cat …/asks/graphs.json
{"ok": true, "answer": "answer to: graphs of the head of this branch: list what must change.", "agent": "claude", "durationMs": 1863, "costUsd": 0}
```

The same with the real agent on claude-haiku-5-5:

```text
$ for n in one two three; do runpane ask --agent claude --model haiku --repo fixb --timeout 3m --json \
    --prompt "Reply with exactly the word $n and nothing else." > $n.json & done; wait
15:00:59.78 → 15:01:09
one   ok 'one'   haiku 9072 ms $0.00112
two   ok 'two'   haiku 9115 ms $0.00233
three ok 'three' haiku 9214 ms $0.00108
```

- The three calls ran in parallel: 9.3 s of wall time for three calls of about 9.1 s each.
- An ask runs in the calling process. It runs `claude -p … --tools=Read,Grep,Glob` from `PATH` in the asker's working directory, so
  it can't write `ui-review.md` or graphs.
- The step writes the files from the answers. Our UI review, which must write `ui-review.md`, has two options:
  - return the file's text as its answer;
  - run as an agent step instead.
- `runpane ask` takes `claude`, `codex`, `cursor` or `opencode`, not Pi.

The unplanned real call mentioned in the introduction: before the `PATH` fix in "The seam", the first exploratory run's asks step
started three real `claude -p` calls. I killed them within seconds; they wrote nothing.

## 7. A `run:` step's output and the next brief

Run A's `code-review` brief after the gate step (the stub printed "sf-ticket skeleton step: gate (placeholder …)"):

```text
Pane profile sf-ticket 0.1.0, step "code-review": you are the code-reviewer. Goal: Review the head and decide what must change.
The request: ticket 7: add a greeting Previous step: gate › green: Gate, captures and page exited with 0. Read first: …
```

A command step that tries to report (`spike-report`):

```text
$ "$PANE_RUNPANE_BIN" report --outcome green --summary-file "$PANE_SCRATCH_DIR/cmd.out"     # inside the run: step
This tab is not the current step of spike-report run 152270da… (it is at cmd, running), so the outcome "green" was not recorded.
report exit 1
history: [cmd › green, command, "Command exited with 0."], [agent › done, …]
```

An agent's summary does carry. This is run A's `implement` brief after the review's findings:

```text
Previous step: code-review › findings: fake code-review reported findings; wrote sf-fake-code-review-1.txt
```

- Every tab of a run's Pane has the same `PANE_SCRATCH_DIR` (`<worktree>/.pane/scratch`), `PANE_SESSION_DIR` and
  `PANE_WORKSPACE_PATH`. Checked by diffing the fake agent's environment against a command step's.
- The convention for sf-ticket is that a `run:` step writes `$PANE_SCRATCH_DIR/<step>.md`, and the next step's `goal` names it.
  The gate summary and the review page path go there.

## 8. Locks across Panes, and launching into a Session on a branch

Three runs of `spike-branch`, each waiting on its last card:
- b1 in a new Session S1;
- b2 launched with `--session S1`;
- b3 in a new Session S2.

```text
$ runpane profiles launch spike-branch --prompt "branch two" --repo fixb --session __orchestration_session_ea1c5f58…__ --yes --json
{"ok": true, "run": {"sessionId": "__orchestration_session_ea1c5f58…__", "paneId": "641baca2…", …}}   # S1, a new Pane
$ cat $SF_PANE_TRACE/branch.txt          # b1's first step: git checkout -B sf/ticket-286
Switched to a new branch 'sf/ticket-286'
sf/ticket-286
$ROOT/fixb/worktrees/spike-branch-branch-one

$ runpane lock acquire --name sf-gate --ttl 5m --pane <b1> --panel <b1 terminal> --json
{"ok": true, "acquired": true, "lock": {"scope": "session", "sessionId": "…ea1c5f58…", …}}
$ runpane lock acquire --name sf-gate --ttl 5m --wait 1500 --pane <b2> --panel <b2 terminal> --json      # same Session
{"ok": false, "acquired": false, "timedOut": true, "waitedMs": 1517, "heldBy": {"paneId": "<b1>", …}}   exit=1
$ runpane lock acquire --name sf-gate --ttl 5m --wait 1500 --pane <b3> --panel <b3 terminal> --json      # Session S2
{"ok": true, "acquired": true, "lock": {"scope": "session", "sessionId": "…f5423dc2…", …}}            exit=0
$ runpane lock acquire --name sf-machine-gate --ttl 2m --note "from the loop, no Pane" --json
{"ok": true, "acquired": true, "lock": {"scope": "global", "owner": {"kind": "external", …}}}
$ runpane lock acquire --name sf-machine-gate --ttl 2m --wait 1500 --pane <b3> --panel <b3 terminal> --json
{"ok": true, "acquired": true, "lock": {"scope": "session", …}}                                       # no contention
```

The same from inside a real `run:` step (`spike-lock`: the step runs `"$PANE_RUNPANE_BIN" lock acquire --name sf-gate --ttl 5m`,
then sleeps 20 s), with a second run launched into its Session:

```text
### the gate step took                     acquired true, scope session, owner {pane 12f1c9d3, panel e9f575f8 (the step's tab)}
### run 1 while its step sleeps            step gate, running
### second Pane, same Session, meanwhile   acquired false, timedOut true, heldBy {pane 12f1c9d3, panel e9f575f8}
### run 1 after its step exited            step hold, history [gate › done]
### second Pane after the step exited      acquired true, owner {pane 230d7e12}          # released with the tab, not by the 5 m TTL
```

- A run's Pane always belongs to its Session, so a `runpane lock` taken in a run step only excludes the Session's other Panes, and only
  while the step's tab runs.
  - With one Session per ticket, it can't serve as the machine-wide gate queue. Our `shipgate` queue stays for that.
  - Even one shared Session, or a global lock, would only give a mutex: one gate at a time. That is the count of gates the owner ruled
    out in sf#223, where the queue admits gates by free memory and load instead.
  - `runpane lock` fits resources inside one ticket's Session, such as its throwaway test database.
- `--session` puts the run in an existing Session, but always in a **new** Pane and worktree. Pane names the branch
  `<profile>-<prompt slug>` (`sf-ticket-ticket-7-add-a-greeting`, `spike-branch-branch-one`).
- There is no flag for a branch or an existing Pane. To continue an open PR, sf-ticket's survey step runs
  `git checkout -B <branch> origin/<branch>` in the new worktree. Pane's Pane name keeps the original slug.

## Decisions taken for the next tickets (recommended options; the owner judges them on the page)

- **sf-ticket profile (#254):**
  - every step id is our own;
  - `run:` steps write `$PANE_SCRATCH_DIR/<step>.md`, and the next goal names it;
  - the survey step checks out a PR's branch when one carries the ticket;
  - the graphs and UI review return their file text as the ask answer, and the step writes the files;
  - cards are looked up from the run each time.
- **Gate queue:** stays `shipgate` (machine-wide). `runpane lock` is for resources inside one Session.
- **sf-idea (#260):** its grill loop uses a profile-wide `loop_limit`, and rounds past it ask the owner to go on.
- **Installing profiles (#287):** `sdlc-sync` installs our skills into `<PANE_DIR>/profiles/skills/` and must not swap a profile
  under active runs (follow-up below).
- **Tests:** every later ticket uses `pane/testing/isolated_pane.py`. Cards are answered as Autopilot's panel inside the isolated Pane
  only.

## Follow-ups

- Runs aren't pinned, so installing a profile changes active runs. `sdlc-sync` should install only when no run of that profile is
  active, or under a versioned name: https://github.com/ThangVuNguyenViet/software-factory/issues/297
- Pane has no CLI to stop a run or to answer a profile card as the person. These are Pane's to add. Until then the harness stops the
  daemon and answers as Autopilot inside the isolated Pane.
