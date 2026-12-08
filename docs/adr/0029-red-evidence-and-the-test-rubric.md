---
status: accepted
date: 2026-12-06
decided-by: owner (6 Dec 2026: "no useless tests; tests only where there is a clear signal", "evidence per behaviour change, not TDD everywhere")
---

# Red evidence and the test rubric

Agents write tests that cannot fail: they restate the code, text-match a prompt, mock the system under test, or were never run red. The tdd skill states the rules to the writer; nothing checked them afterwards (research: `~/tmp/useless-tests/research.md`, 19 classes).

**Decision.** Every behaviour change in a PR is backed by one declared kind of evidence, chosen by the implementor and written in the PR body: (a) a red-then-green test, for a bug fix or logic with an independent oracle; (b) a verification run with the repo's verify skill, for a flow; (c) a formal check, where a bug is costly; (d) a named exception ("No test: prompt text, UI copy, config values, styling, layout"). The implementor asks "write nothing?" first; the order of questions is unit test, integration test, user-level verification run, formal model, nothing.

Code checks only facts, from git (`bin/dispatch test-evidence`, `dispatcher/redcheck.py`, `testrules.py`, `mutation.py`):

- **Red evidence.** For each test the PR adds and names in its Red section, the commit that added it is checked out; the test must fail there for the behaviour (an ImportError or NameError does not count) and pass at the head. A failure sends the PR back to the same implementor, as verify-failed does. `worker-done` for a code PR is refused until the evidence is recorded for the current head.
- **Static rules** on new or changed tests: an assertion-free test is a hard fail; text-match, mocking the system under test, a test-only seam, sleeps and print-only tests are flags for the critic.
- **Mutation** on the changed lines (StrykerJS `--incremental`, mutmut; Dart none) is advisory: a flag for a new test that kills no mutant. A repo without the tool is skipped in one line; the tool is never installed into a product repo.

The critic judges what code cannot, with the rubric in `sdlc/roles/review.md` (the useless classes, each a Must-Fix) and the code-review skill on both axes. The review page shows a Red panel per slice (test, failing line at its commit, passing at head) and the verification or formal run when there is one. Whether a ticket needs a verification run or a formal model is a judgement the design session writes in the design doc; no code rule.

**Not decided here.** Deleting our own useless tests: `~/tmp/god-finish/useless-tests-audit.md` lists them with evidence, and nothing is deleted before the owner sees it.

## Amended 7 Dec 2026: a time-out is no answer (sf#809)

Owner, 7 Dec 2026, on the sf#809 design session (accepted every recommendation). A Red test that hits its time limit, at its commit
or at the head, is neither red evidence nor "fails at the head": the check runs it once more on the first quieter machine (the gate's
re-run, ADR 0035 item 9, sf#798), and a second time-out, or no machine that allows, is a problem named as a time-out that never sends
the PR back to its implementor. Every run the check starts is in its own process group, stopped whole at the limit (ADR 0035 item 1).
Rejected: a "not checked" note (a PR could merge with a Red test nobody saw fail); a re-run on the same machine (still busy); no
automatic re-run (an agent must remember it).
