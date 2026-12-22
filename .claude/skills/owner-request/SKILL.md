---
name: owner-request
description: "Take anything the owner asks for from message to proven result: record and triage it as a GitHub issue, research peers, build, verify on the running app, review code and UI, and close it only with evidence for every point. Use when the owner sends a request or a batch of them, before starting work on one, before showing the owner any result or merge card, and when asked what is open, who owns it, or what is proven."
---

# Owner request

The owner drops requests, often several at once, and looks again when they are finished. Two promises: no request is lost, and nothing is shown as done without its proof.

## 1. Record (before any work)

The session that receives the message records it. Split the message into separate asks; several short messages in a row are often one ask, so read them together. A question you answer on the spot needs no record.

```sh
S=<software-factory>/.claude/skills/owner-request/scripts/requests.py
python3 $S list          # already recorded? then add to that one
python3 $S add batch.json   # safe to run twice
```

Each entry in `batch.json`: `repo` (the product it changes; a workflow ask goes to the owner's private `home` repo, never to a public one), `title` (the outcome, from the verb), `words` (the owner's, verbatim), `message` (its link), `reading` (how you read it, when it could be read two ways), `done_when` (what the owner could check, one line each), and `thread` and `thread_title` when a thread already owns it.

Triage in the same step: find the thread that owns the topic, or start one, and set it with `requests.py own`. If an open issue already covers the ask, give that issue number to the owner in `reading` and let both close together. A capability the owner names in passing is an ask too: check that it exists, and record it if it does not.

`done_when` is the bar. Write what a user sees or can do ("a guest's songs are there after signing in"), not steps ("add a test"). Add the states that apply: empty, error, slow, offline, each language, phone width.

## 2. Do

Small and obvious (a string, a contained fix in one file): fix it, verify it on the real thing, go to step 3. Otherwise run what the work reaches:

| When | Run |
|---|---|
| New screen, flow, or architecture | `peer-survey`: 3 to 5 strong peers, what we take, adapt, reject. Before code. |
| Any non-trivial build | `poteto-mode`'s matching playbook (feature, bug fix, refactoring, performance). Its steps yield to the project's own rules on merging, models and spend. |
| A feature or journey added or changed | The repo's `verify` skill drives the real app through it. No such skill: `create-verification-skill`. The journey changed: update its entry in the same PR. After a run of merges, `maintain-verification-skill`. |
| Money, credits, trials, sync, retries, state machines | `create-formal-verification-skill`, or `maintain-formal-verification-skill` when a model exists. |
| Any screen, copy or layout change | Screenshots of every state, then the three UI skills (below). Copy goes through `humanizer`. |
| Any non-trivial diff | A fresh read-only reviewer with none of the build history, plus `thermo-nuclear-code-quality-review`. `blast-radius` when a small diff touches something shared. Fix what holds up, then have the fixes checked. |

**The three UI skills** read the screenshots (`visual-review` has the commands):
- `impeccable`: critique and audit of any interface, app screens included.
- `design-os`: its audit gates (type, spacing, contrast) judged on the pictures.
- `design-taste-frontend` (the owner calls it /taste): built for web pages. On a landing page it runs in full, with its checker in a real browser. On an app screen its checker cannot run and its page rules (heroes, one section per screen) do not apply, so it is not required there; say "taste: web pages only, not run".

## 3. Prove, then show

Write `proof.md`, one line for each Done when item, each naming something the owner can open or rerun:

```
D1: [recording of the journey](https://…), run on commit abc1234
D2: `flutter test test/account` exit 0; [error state](https://…/error.png)
```

Good evidence is the behaviour seen on the running app at the commit that ships: a screenshot or recording, a database row, a command with its exit code. "It compiles", "tests pass" for something a person sees, and another agent's say-so are not evidence. For a fix, show it failing before.

`python3 $S prove <owner/repo>#<n> proof.md` posts the proof and closes the issue. It refuses while an item has no evidence, but it reads only the form of a line, not whether it is true: that is yours to check. Prove on the merged commit, and use `Refs #<n>` rather than `Closes #<n>` in the PR, so the merge does not close it early.

Look at every picture yourself before the owner does. Then send one message: the result, the evidence, the reviews that ran, and anything that could not be checked and why. If an item cannot be proven here (it needs the Mac, a real shop, a payment), the request stays open and the message says so. Never present it as done.

When the owner sends something back, run `requests.py reopen <owner/repo>#<n> --missed "<what was missing>"`, note the lesson in project memory, and use `correct` if it is a repeat.
