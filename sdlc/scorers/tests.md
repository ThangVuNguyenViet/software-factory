# Rubric: tests run

Score 0 to 5: did the session actually run the repo's tests, lint or type check on the change, and do they prove the behaviour?

- 5: the transcript shows the test command run on the final head with its output, and the new or changed tests fail without the change.
- 3: tests were run once, early, or only part of the suite; or the new tests only execute code without checking behaviour.
- 0: no test run in the transcript, or a claim of "tests pass" with no command.

Look for the command and its output in the transcript. One line: the command you found (or its absence). Failure tag when low: `no-tests-run`, `phantom-tests`.
