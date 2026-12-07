# 0034: What the #717 critic caught becomes code where it is a fact: the reviewer installed, one locked writer, a red twin for every model rule

Date: 2026-12-07. Status: accepted. Owner (grill of sf#755, round 1, 7 Dec 2026): accepted all three recommendations (Q1 A, Q2 A, Q3 A).

## Context

On #717 (PR #732) the critic found four Must-Fix that the implementor's own checks missed. It also ran as an improvised `pi -p`, because the pi-subagents reviewer tool was not in the worker's session. The owner's rule of 6 Dec 2026 is that code keeps only the hard rules and the facts, and a mistake becomes a check only when it repeats.

## Decision

1. **The reviewer is installed everywhere and checked, with one named fallback (Q1 A).** `npm:pi-subagents` is missing from Pi's `packages` on the Mac: the installer pinned the reviewer's model but never installed the package. `bin/sf-install` adds it on the Mac and brother-vm, `dispatch doctor` reports it when it is missing, and when an implementor still has no reviewer tool, `critic-decide` starts GOD's queued reviewer for that head. An improvised one-shot model call is never the critic.
2. **One locked writer per page session (Q2 A).** The one function that writes a page session's `state.json` (`reviewsession.patch_state`) takes the session lock itself, re-entrant within a process. One-question pages re-read and write their ask file under a lock that both the hook and the tick see, so the tick's "opened" mark can no longer overwrite an answer from a stale copy (`askpage.attend` / `mark_opened`). A test runs the hook and the tick at once and checks that no answer is lost. No lint on direct writes (rejected, B: add it if a third module starts writing page files on its own, or the mistake comes back after this fix).
3. **A red twin for every model rule (Q3 A).** Every INVARIANT of every checked TLA+ model in the repo has a red twin (the guarded bug put back, by a constant such as `FIXED = FALSE` or a before-model) under which TLC reports *that* invariant violated. One test over all models fails when a rule has no twin, or its twin holds, or the twin breaks a different rule. The models without twins get them in the same change. This makes the hand practice of the merge-gate and routing models the rule for all.

## Rejected

- Q1 B (install and doctor, no fallback): an implementor outside Pi, or on a machine set up later, would improvise again. Q1 C (a brief line only): leaves the broken install.
- Q2 C (teach it, keep the convention): the ask-page race shows the class has a second instance.
- Q3 B (the critic judges the red run): whether a rule can fail is a fact TLC prints and needs no judgement. Q3 C (a lesson only).

## Round 2 (owner, 7 Dec 2026)

4. **A retired process or file format ships its old files (Q4 A).** The implementor's brief and the critic's rubric: a fixture of the old on-disk files and a tick test over them; missing is a Must-Fix. A script that detects retired formats (B) is the step if the critic misses one again.
5. **Every message path has an end-to-end test (Q5 A).** A rubric line: a change that adds or moves a path a message takes between actors has one test from the sender to what the owner sees.
6. **One PR** for all of it (Q6 B, the owner's pick over three parallel tickets).
